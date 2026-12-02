"""Behavioral regressions: immutable revisions, stale render refusal, encoded edges."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import wave
from unittest import mock

from scripts.narration_revision import active_revision, digest, mix, prepare, validate_render_inputs
from scripts.review_caption_frames import extract
from scripts.token_plan_video import record_status
from tools.video.video_compose import VideoCompose
from schemas.artifacts import validate_artifact


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'Requires FFmpeg')
class NarrationRevisionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = self.root / 'project'
        self.project.mkdir()
        (self.project / 'project.json').write_text('{"project_id":"project"}')
        self.audio = self.root / 'voice.wav'
        with wave.open(str(self.audio), 'wb') as w:
            w.setparams((1, 2, 48000, 0, 'NONE', 'not compressed'))
            w.writeframes(b'\0\0' * 48000)
        self.request = self.root / 'request.json'
        self.request.write_text(json.dumps({'input': {'text': '你好。'}}))
        self.native = self.root / 'native.json'
        self.native.write_text(json.dumps({'events': [{'output': {'type': 'sentence-end', 'sentence': {'words': [
            {'text': '你好。', 'begin_time': 100, 'end_time': 800}]}}}]}))
        self.asr = self.root / 'asr.json'
        self.asr.write_text(json.dumps({'output': {'text': '你好。', 'sentence': {'words': [
            {'text': '你好', 'begin_time': 300, 'end_time': 850}]}}}))
        self.args = argparse.Namespace(project=self.project, revision='voice-v1', audio=self.audio,
            tts_request=self.request, tts_response=self.native, asr_response=self.asr, duration=2, offset_ms=100)

    def tearDown(self):
        self.temp.cleanup()

    def test_revision_detects_changed_source_and_never_overwrites_previous(self):
        path = prepare(self.args)
        original = path.read_bytes()
        with self.assertRaises(FileExistsError):
            prepare(self.args)
        self.assertEqual(path.read_bytes(), original)
        self.request.write_text('{"input":{"text":"不同。"}}')
        with self.assertRaisesRegex(ValueError, 'Stale'):
            active_revision(self.project)

    def test_failed_revision_preserves_active_and_successful_revision_rejects_old_edit(self):
        first = prepare(self.args)
        self.args.revision = 'voice-v2'
        with mock.patch('scripts.narration_revision.subprocess.run', side_effect=subprocess.CalledProcessError(1, 'fixture')):
            with self.assertRaisesRegex(ValueError, "previous active revision preserved"): prepare(self.args)
        self.assertEqual(active_revision(self.project)[0], first)
        self.args.revision = 'voice-v3'
        prepare(self.args)
        with self.assertRaisesRegex(ValueError, 'rebuild edit anchors'):
            validate_render_inputs({'output_path': str(self.project/'renders/final.mp4'),
                'edit_decisions': {'metadata': {'narration_revision': 'voice-v1'}}})

    def test_actual_mixer_and_guard_validate_props_and_mixed_audio(self):
        path = prepare(self.args)
        mixed = mix(self.project, None, .3)
        manifest = json.loads(path.read_text())
        props = self.root/'props.json'
        pages = json.loads(Path(manifest['files']['timing']['path']).read_text())['caption_pages']
        props.write_text(json.dumps({'captions': pages}))
        inputs = {'output_path': str(self.project/'renders/final.mp4'), 'audio_path': str(mixed),
            'edit_decisions': {'metadata': {'narration_revision': 'voice-v1'},
             'subtitles': {'source': manifest['files']['subtitles']['path']},
             'composition_mode': 'atelier', 'bespoke': {'props_path': str(props)}}}
        validate_render_inputs(inputs)
        props.write_text('{"captions":[]}')
        with self.assertRaisesRegex(ValueError, 'props.captions'): validate_render_inputs(inputs)
        self.assertTrue(manifest['timing_comparison']['review_required'])
        self.assertEqual(manifest['timing_comparison']['rows'][0]['start_difference_ms'], 200)
        mixed.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'Stale revision mix'): active_revision(self.project)

    def test_explicit_numeric_equivalence_remains_supported(self):
        self.request.write_text(json.dumps({'input':{'text':'三十三。'}}))
        self.native.write_text(json.dumps({'events':[{'output':{'type':'sentence-end','sentence':{'words':[
            {'text':'三十三。','begin_time':100,'end_time':800}]}}}]}))
        self.asr.write_text(json.dumps({'output':{'text':'33。','sentence':{'words':[
            {'text':'33','begin_time':300,'end_time':850}]}}}))
        normal=self.root/'equivalence.json';normal.write_text(json.dumps({'三十三':'33'}))
        self.args.normalization_json=normal
        path=prepare(self.args)
        self.assertIn('normalization_json',json.loads(path.read_text())['files'])

    def test_approved_spelling_and_explicit_timing_repair_remain_separate_from_asr(self):
        native = json.loads(self.native.read_text())
        native['events'][0]['output']['sentence']['words'][0]['text'] = '你号。'
        self.native.write_text(json.dumps(native))
        equivalents = self.root / 'equivalents.json'
        equivalents.write_text(json.dumps({'你号': '你好'}))
        self.args.normalization_json = equivalents
        review = self.root / 'timing-review.json'
        asr_hash = digest(self.asr)
        review.write_text(json.dumps({'asr_sha256': asr_hash, 'changes': [
            {'cue': 1, 'text': '你好。', 'startMs': 350, 'evidence': 'Waveform onset'}
        ]}))
        self.args.timing_review = review
        manifest = json.loads(prepare(self.args).read_text())
        pages = json.loads(Path(manifest['files']['timing']['path']).read_text())['caption_pages']
        self.assertEqual((pages[0]['word'], pages[0]['startMs']), ('你好。', 350))
        self.assertEqual(digest(self.asr), asr_hash)
        self.assertEqual(manifest['files']['timing_review']['sha256'], digest(review))

    def test_revision_mutation_during_render_fails_after_render(self):
        from tools.base_tool import ToolResult
        prepare(self.args)
        def fake_render(_self,inputs):
            self.request.write_text('{"input":{"text":"changed"}}')
            return ToolResult(success=True,data={'render_completed':True})
        with mock.patch.object(VideoCompose,'_render',fake_render):
            result=VideoCompose().execute({'operation':'render','output_path':str(self.project/'renders/final.mp4')})
        self.assertFalse(result.success)
        self.assertIn('changed during render',result.error)

    def test_nonfinite_native_timing_cannot_be_accepted(self):
        value=json.loads(self.native.read_text());value['events'][0]['output']['sentence']['words'][0]['begin_time']=float('nan')
        self.native.write_text(json.dumps(value))
        with self.assertRaisesRegex(ValueError,'Invalid native'): prepare(self.args)
        self.assertFalse((self.project/'artifacts/narration-active.json').exists())

    def test_invalid_revision_id_cannot_escape_project(self):
        self.args.revision = '../escape'
        with self.assertRaises(ValueError): prepare(self.args)
        self.assertFalse((self.root/'escape').exists())

    def test_encoded_adjacent_cues_replace_instead_of_becoming_empty(self):
        video = self.root/'clip.mp4'
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=s=160x90:r=30:d=2',
                        '-c:v','libx264',str(video)],check=True)
        captions = self.root/'captions.srt'
        captions.write_text('1\n00:00:00,100 --> 00:00:00,500\n你好\n\n2\n00:00:00,500 --> 00:00:01,000\n再见\n')
        report = extract(video,captions,self.root/'frames')
        off = next(c for c in report['cases'] if c['cue']==1 and c['mode']=='off')
        self.assertEqual(off['expected_text'],'再见')
        self.assertEqual(report['status'],'unverified')
        self.assertTrue((self.root/'frames'/off['file']).exists())
        with self.assertRaises(ValueError): extract(video,captions,self.root/'frames')

    def test_raw_render_review_cannot_certify_listening_or_burned_pixels(self):
        video = self.root/'plain.mp4'
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=s=320x240:r=30:d=2',
                        '-f','lavfi','-i','sine=frequency=600:duration=2','-c:v','libx264','-c:a','aac',str(video)],check=True)
        srt = self.root/'dummy.srt';srt.write_text('1\n00:00:00,100 --> 00:00:01,000\n没有烧进画面的文字\n')
        result = VideoCompose()._run_final_review(video,edit_decisions={'subtitles':{'enabled':True,'source':str(srt)}})
        self.assertNotEqual(result['status'],'pass')
        self.assertIsNone(result['checks']['audio_spotcheck']['mix_intelligible'])
        self.assertIsNone(result['checks']['audio_spotcheck']['music_present'])
        self.assertIsNone(result['checks']['subtitle_check']['subtitles_present'])
        validate_artifact('final_review',result)


class PollingTests(unittest.TestCase):
    def test_only_status_transitions_logged_and_wait_bounded(self):
        job={'state':'PENDING'}
        changed,wait=record_status(job,'RUNNING');self.assertTrue(changed)
        for _ in range(9):
            changed,wait=record_status(job,'RUNNING');self.assertFalse(changed);self.assertLessEqual(wait,60)
        self.assertEqual(len(job['history']),1)
        changed,wait=record_status(job,'SUCCEEDED');self.assertTrue(changed);self.assertEqual(wait,0)
        self.assertEqual(len(job['history']),2)

class SpeechRecoveryTests(unittest.TestCase):
    def test_unknown_asr_response_keeps_record_and_blocks_paid_resubmission(self):
        from scripts import token_plan_speech
        import requests
        import os
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);audio=p/'a.wav';audio.write_bytes(b'fixture');record=p/'result.json'
            argv=['speech','recognize','--audio',str(audio),'--result',str(record)]
            with mock.patch.dict(os.environ,{'TOKEN_PLAN_API_KEY':'fixture'}), mock.patch('sys.argv',argv):
                with mock.patch.object(token_plan_speech.requests,'post',side_effect=requests.Timeout):
                    with self.assertRaisesRegex(SystemExit,'pending result'):token_plan_speech.main()
                self.assertEqual(json.loads(record.read_text())['state'],'recognition_pending')
                with mock.patch.object(token_plan_speech.requests,'post') as post:
                    with self.assertRaises(SystemExit):token_plan_speech.main()
                    post.assert_not_called()


class VideoQueryRecoveryTests(unittest.TestCase):
    def test_http_query_failure_does_not_reject_or_duplicate_running_task(self):
        from scripts import token_plan_video
        import os
        with tempfile.TemporaryDirectory() as tmp:
            job=Path(tmp)/'job.json';job.write_text('{"task_id":"fixture","state":"RUNNING"}')
            response=mock.Mock(ok=False,status_code=503,text='{"code":"ServiceUnavailable"}')
            with mock.patch.dict(os.environ,{'TOKEN_PLAN_API_KEY':'fixture'}), mock.patch('sys.argv',['video','status','--job',str(job)]):
                with mock.patch.object(token_plan_video.requests,'get',return_value=response), mock.patch.object(token_plan_video.requests,'post') as post:
                    with self.assertRaisesRegex(SystemExit,'original task'):token_plan_video.main()
                    post.assert_not_called()
            data=json.loads(job.read_text());self.assertEqual(data['state'],'RUNNING');self.assertEqual(data['task_id'],'fixture')
