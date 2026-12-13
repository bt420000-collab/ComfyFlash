import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from engine import haishen
from engine.tests import test_unified_video as fixtures


class NativeTaraTests(unittest.TestCase):
    setUp = fixtures.UnifiedVideoTests.setUp

    def test_pika_routes_native_and_dmd_keeps_legacy(self):
        self.flash._cfg['tone_backends']['t8'] = 'auto'
        self.caps.return_value['capabilities'].append('tara_pika')
        video = self.root / 'motion.mp4'
        video.touch()
        info = dict(frame_count=73, duration_s=73/24, fps=24, audio_present=True, width=64, height=64)
        with patch('engine.core.media.probe_video', return_value=info):
            check = self.flash.preflight('t8', image_in=[self.image, self.image], video_in=video,
                                         duration=4.5, **self.request)
            self.assertTrue(check['ok'], check)
            self.assertEqual((check['backend'], check['mode']), ('haishen', 'motion_transfer'))
            self.assertEqual(check['resolved']['aligned_frame_count'], 73)
            dmd = self.flash.preflight('t8', image_in=self.image, video_in=video,
                                       steps=8, sampler='euler', scheduler='simple', **self.request)
            self.assertTrue(dmd['ok'], dmd)
            self.assertEqual(dmd['backend'], 'comfy')
        self.caps.return_value['capabilities'].remove('tara_pika')
        with patch('engine.core.media.probe_video', return_value=info):
            old = self.flash.preflight('t8', image_in=self.image, video_in=video, **self.request)
            self.assertEqual(old['backend'], 'comfy', old)

    def test_native_play_forwards_motion_roles_and_reference_size(self):
        from engine.bank import video_routes
        from types import SimpleNamespace
        spec, render_native = video_routes.route('t8', 'motion_transfer', 'haishen')
        run = SimpleNamespace(spec=spec,
                              image_paths=['identity.png', 'scene.png'], video_path='motion.mp4',
                              params={'ref_image_size': 'max'})
        with patch.object(haishen, 'render') as render:
            render_native(run)
        self.assertEqual(render.call_args.kwargs, dict(references=run.image_paths,
            reference_video=run.video_path, motion_transfer=True, reference_image_size='max'))

    def test_dmd_selects_its_capability_and_model_pair(self):
        self.flash._cfg['tone_backends']['t8'] = 'haishen'
        self.flash._cfg.setdefault('haishen', {})['tara_dmd_assets'] = dict(
            diffusion='dmd-nvfp4.safetensors', dit_base='dmd-base.safetensors')
        self.caps.return_value['capabilities'].append('tara_dmd')
        video = self.root / 'motion.mp4'
        video.touch()
        info = dict(frame_count=73, duration_s=73/24, fps=24, audio_present=False, width=64, height=64)
        with patch('engine.core.media.probe_video', return_value=info):
            result = self.flash.validate_request('t8', image_in=self.image, video_in=video,
                steps=8, sampler='euler', scheduler='simple', **self.request)
        self.assertEqual(result['backend'], 'haishen')
        self.assertEqual(self.flash._check_models.call_args.args[0]['models']['diffusion'], 'dmd-nvfp4.safetensors')
        self.assertEqual(self.flash._check_models.call_args.args[0]['models']['dit_base'], 'dmd-base.safetensors')

    def test_tone_info_reports_dmd_assets_and_capability_separately(self):
        self.flash._cfg['tone_backends']['t8'] = 'haishen'
        self.caps.return_value['capabilities'].append('tara_pika')
        original = self.flash._model_dependencies
        with patch.object(self.flash, '_model_dependencies', side_effect=lambda models:
                [{**row, 'exists': True} for row in original(models)]):
            first = self.flash.tone_info('t8')['sampling_preset_readiness']
            self.caps.return_value['capabilities'].append('tara_dmd')
            both = self.flash.tone_info('t8')['sampling_preset_readiness']
        self.assertTrue(first['pika']['ready'])
        self.assertFalse(first['dmd']['ready'])
        self.assertEqual(both['dmd']['engine_capability'], 'tara_dmd')
        self.assertTrue(both['dmd']['ready'])

    def test_motion_metadata_records_actual_dense_bf16_sampling(self):
        from types import SimpleNamespace
        info = {'policy': 'eco'}
        worker = SimpleNamespace(recipe='tara-pika-nvfp4', process=None)
        engine = haishen._engine_block(info, worker, 'test', {}, {},
            {'capability': 'tara_pika', 'inputs': []}, 'balanced', False)
        self.assertEqual(engine['sampling']['attention'], 'bf16')
        self.assertIsNone(engine['sampling']['sparse'])
        self.assertEqual(engine['sampling']['preset'], 'pika')

    def test_dmd_progress_reads_the_step_count_from_the_trace_payload(self):
        trace = self.root / 'engine.jsonl'
        trace.write_text('{"event":"dit_step","data":{"step":1,"steps":8}}\n', encoding='utf-8')
        progress = haishen.Progress('t8', 'dmd-test')
        with patch.object(progress, 'say') as say:
            progress.poll(trace)
        say.assert_called_once_with('DiT 1/8')


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg required')
class SoundtrackTests(unittest.TestCase):
    def test_source_tone_replaces_generated_audio_and_silent_source_stays_silent(self):
        import json
        import numpy as np
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = []
            for name, frequency in [('generated', 880), ('source', 440), ('silent', None)]:
                path = root / f'{name}.mp4'
                args = ['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=64x64:rate=24:duration=1']
                if frequency:
                    args += ['-f', 'lavfi', '-i', f'sine=frequency={frequency}:sample_rate=32000:duration=1', '-c:a', 'aac']
                args += ['-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(path)]
                subprocess.run(args, check=True, capture_output=True)
                paths.append(path)
            for source, expected_audio in [(paths[1], True), (paths[2], False)]:
                out = haishen._source_soundtrack(paths[0], source, frames=24, fps=24,
                                                 source_audio=expected_audio)
                probe = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-count_frames',
                    '-show_streams', '-of', 'json', str(out)]))['streams']
                self.assertEqual(int(next(s for s in probe if s['codec_type']=='video')['nb_read_frames']), 24)
                self.assertEqual(any(s['codec_type']=='audio' for s in probe), expected_audio)
                if expected_audio:
                    pcm = subprocess.check_output(['ffmpeg', '-v', 'error', '-i', str(out),
                        '-map', '0:a:0', '-ac', '1', '-ar', '16000', '-f', 'f32le', '-'])
                    values = np.frombuffer(pcm, '<f4')[:16000]
                    frequency = np.argmax(abs(np.fft.rfft(values))) * 16000 / len(values)
                    self.assertAlmostEqual(frequency, 440, delta=2)
                out.unlink()


if __name__ == '__main__':
    unittest.main()
