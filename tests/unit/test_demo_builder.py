"""Contracts for the account-free synthetic replay; no product imports or services."""
import base64
import copy
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import tempfile
import unittest

from tools.demo.build_demo import DEFAULT_STORY, build_demo, validate_story

SHA = 'a' * 40


class ParsedPage(HTMLParser):
    def __init__(self, page):
        super().__init__(convert_charrefs=False)
        self.scripts = []
        self.styles = []
        self.tags = []
        self.csp = ''
        self.active = None
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        self.tags.append((tag, attributes))
        if tag == 'script':
            self.scripts.append({'attrs': attributes, 'text': ''})
            self.active = self.scripts[-1]
        if tag == 'style':
            self.styles.append({'text': ''})
            self.active = self.styles[-1]
        if tag == 'meta' and attributes.get('http-equiv') == 'Content-Security-Policy':
            self.csp = attributes['content']

    def handle_data(self, data):
        if self.active is not None:
            self.active['text'] += data

    def handle_endtag(self, tag):
        if tag in ('script', 'style'):
            self.active = None


class DemoBuilderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.story = json.loads(DEFAULT_STORY.read_text(encoding='utf-8'))

    def custom_story(self, story):
        source = self.directory / 'story.json'
        source.write_text(json.dumps(story, ensure_ascii=False), encoding='utf-8')
        return source

    def test_one_synthetic_story_and_one_final(self):
        page = build_demo(self.directory / 'demo', SHA)
        self.assertEqual([p.name for p in page.parent.iterdir()], ['index.html'])
        parsed = ParsedPage(page.read_text(encoding='utf-8'))
        payload = json.loads(parsed.scripts[0]['text'])
        self.assertEqual(payload['source_revision'], SHA)
        self.assertEqual(payload['story'], self.story)
        self.assertEqual(len(self.story['events']), 9)
        self.assertEqual(sum(e['kind'] == 'final' for e in self.story['events']), 1)
        self.assertEqual(self.story['tasks'][2]['depends_on'], ['demo-original'])
        self.assertIn('受控演示数据，不是实时模型执行', page.read_text(encoding='utf-8'))

    def test_script_closure_and_unicode_are_inert_and_csp_hashes_match(self):
        payload = '</script><script>globalThis.demoInjected=1</script><img src=x onerror=alert(1)>&' + chr(0x2028) + chr(0x2029)
        self.story['title'] = payload
        page = build_demo(self.directory / 'demo', SHA, self.custom_story(self.story)).read_text(encoding='utf-8')
        parsed = ParsedPage(page)
        self.assertEqual(len(parsed.scripts), 2)
        self.assertNotIn('<', parsed.scripts[0]['text'])
        self.assertNotIn(chr(0x2028), parsed.scripts[0]['text'])
        self.assertEqual(json.loads(parsed.scripts[0]['text'])['story']['title'], payload)
        for content in (parsed.scripts[1]['text'], parsed.styles[0]['text']):
            digest = base64.b64encode(hashlib.sha256(content.encode('utf-8')).digest()).decode('ascii')
            self.assertIn("'sha256-" + digest + "'", parsed.csp)
        self.assertIn("connect-src 'none'", parsed.csp)
        script = parsed.scripts[1]['text']
        self.assertNotRegex(script, r'\b(fetch|XMLHttpRequest|WebSocket|EventSource|innerHTML|outerHTML|localStorage|sessionStorage)\b')
        for tag, attributes in parsed.tags:
            self.assertNotIn(tag, ('form', 'iframe', 'img', 'link'))
            self.assertFalse({'src', 'href', 'action'} & set(attributes))

    def test_invalid_order_dependency_transition_closure_and_final_rejected_before_write(self):
        samples = []
        for index, key, value in ((1, 'seq', 3), (4, 'to_state', 'completed'), (6, 'decision_ref', 'demo-missing')):
            sample = copy.deepcopy(self.story)
            sample['events'][index][key] = value
            samples.append(sample)
        sample = copy.deepcopy(self.story)
        del sample['events'][6]['decision']
        samples.append(sample)
        sample = copy.deepcopy(self.story)
        sample['events'][8]['delivery']['failed'] = []
        samples.append(sample)
        sample = copy.deepcopy(self.story)
        sample['tasks'][2]['depends_on'] = ['demo-note']
        samples.append(sample)
        for index, sample in enumerate(samples):
            with self.subTest(case=index):
                output = self.directory / f'invalid-{index}'
                with self.assertRaises(ValueError):
                    build_demo(output, SHA, self.custom_story(sample))
                self.assertFalse(output.exists())

    def test_existing_relative_and_parent_traversal_outputs_are_rejected(self):
        output = self.directory / 'existing'
        output.mkdir()
        marker = output / 'keep'
        marker.write_text('unchanged', encoding='utf-8')
        for candidate in (output, Path('relative-demo'), self.directory / '..' / 'escape-demo'):
            with self.subTest(candidate=str(candidate)):
                with self.assertRaises(ValueError):
                    build_demo(candidate, SHA)
        self.assertEqual(marker.read_text(encoding='utf-8'), 'unchanged')

    def test_alias_parent_is_rejected(self):
        target = self.directory / 'target'
        target.mkdir()
        alias = self.directory / 'alias'
        if os.name == 'nt':
            import _winapi
            _winapi.CreateJunction(str(target), str(alias))
        else:
            alias.symlink_to(target, target_is_directory=True)
        try:
            with self.assertRaisesRegex(ValueError, 'alias'):
                build_demo(alias / 'demo', SHA)
            self.assertEqual(list(target.iterdir()), [])
        finally:
            if os.name == 'nt':
                alias.rmdir()
            else:
                alias.unlink()

    def test_unknown_fields_duplicate_json_and_bad_revision_rejected(self):
        self.story['events'][0]['real_session'] = 'not-accepted'
        with self.assertRaises(ValueError):
            validate_story(self.story)
        duplicate = self.directory / 'duplicate.json'
        duplicate.write_text('{"schema_version":1,"schema_version":1}', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            build_demo(self.directory / 'demo', SHA, duplicate)
        with self.assertRaisesRegex(ValueError, 'Git SHA'):
            build_demo(self.directory / 'demo', 'main')


if __name__ == '__main__':
    unittest.main()
