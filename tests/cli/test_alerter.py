from datetime import datetime
import json
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

import requests

from fledgling.app.entity.location import Location
from fledgling.app.entity.plan import Plan
from fledgling.app.entity.task import Task
from fledgling.cli.alerter import Alerter, FacadeAlerter, ServerChanAlerter
from fledgling.cli.nest_client import NestClient


class AlerterTestCase(unittest.TestCase):
    def setUp(self):
        self.task = Task.new(id_=7, brief='还书')
        self.plan = Plan.new(
            task_id=7, location_id=2, duration=60, trigger_time=datetime(2025, 3, 19, 9),
        )
        self.plan.location = Location.new(id_=2, name='阅览室')

    @patch('fledgling.cli.alerter.subprocess.Popen')
    def test_desktop_reminder(self, popen):
        process = Alerter().alert(plan=self.plan, task=self.task)
        self.assertIs(process, popen.return_value)
        args = popen.call_args[0][0]
        self.assertEqual(args[args.index('-title') + 1], '#7 还书')
        self.assertEqual(args[args.index('-subtitle') + 1], '预定于2025-03-19 09:00:00触发 · 地点：阅览室')
        self.assertEqual(args[args.index('-timeout') + 1], '60')

    @patch('fledgling.cli.alerter.subprocess.Popen')
    def test_missing_or_invalid_name_keeps_original_subtitle(self, popen):
        for location in (None, Location.new(name='  '), Location.new(name='A\nB'), Location.new(name=7)):
            with self.subTest(location=location):
                self.plan.location = location
                Alerter().alert(plan=self.plan, task=self.task)
                args = popen.call_args[0][0]
                self.assertEqual(args[args.index('-subtitle') + 1], '预定于2025-03-19 09:00:00触发')

    @patch('fledgling.cli.alerter.requests.post')
    def test_server_chan_does_not_share_location_by_default(self, post):
        alerter = ServerChanAlerter(channels=['1'], send_key=uuid4().hex)
        alerter.alert(plan=self.plan, task=self.task)
        self.assertEqual(post.call_args[1]['data'], {'channel': '1', 'title': '还书', 'desp': '还书'})

    @patch('fledgling.cli.alerter.requests.post')
    def test_server_chan_opt_in(self, post):
        alerter = ServerChanAlerter(channels=['1'], send_key=uuid4().hex, include_location=True)
        self.plan.location.name = 'A&B <阅览室>'
        alerter.alert(plan=self.plan, task=self.task)
        data = post.call_args[1]['data']
        self.assertEqual(data['title'], '还书')
        self.assertEqual(data['desp'], '还书\n\n地点：A&amp;B &lt;阅览室&gt;')

    @patch('fledgling.cli.alerter.requests.post', side_effect=requests.Timeout)
    def test_server_chan_timeout_still_shows_desktop_reminder(self, post):
        desktop = Mock()
        wechat = ServerChanAlerter(channels=['1'], send_key=uuid4().hex, include_location=True)
        process = FacadeAlerter(desktop, wechat).alert(plan=self.plan, task=self.task)
        self.assertIs(process, desktop.alert.return_value)
        self.assertFalse(post.call_args[1]['allow_redirects'])
        self.assertGreater(post.call_args[1]['timeout'], 0)

    @patch('fledgling.cli.nest_client.logging.debug')
    @patch('fledgling.cli.nest_client.request')
    def test_location_name_is_not_in_debug_log(self, request, debug):
        client = NestClient(email=None, cookies_path=None, hostname='example.invalid',
                            password=None, port=443, protocol='https')
        response = request.return_value
        response.status_code = 200
        response.raw.reason = 'OK'
        response.text = '阅览室'
        for path in ('/location', '/location/2'):
            client.request(pathname=path, method='GET', skip_login=True, params={'name': '阅览室'})
            entry = json.loads(debug.call_args[0][0])['log']['entries'][0]
            self.assertEqual(entry['request']['queryString'], [])
            self.assertEqual(entry['response']['content'], {})
