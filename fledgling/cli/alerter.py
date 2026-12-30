# -*- coding: utf8 -*-
import html
import re
import subprocess
from typing import List

import requests

from fledgling.app.entity.plan import Plan
from fledgling.app.entity.task import Task
from fledgling.app.use_case.event_loop import IAlerter
from fledgling.cli.setting import USER_AGENT


def _location_name(plan: Plan) -> str:
    if plan.location is None:
        return ''
    name = plan.location.name
    if not isinstance(name, str) or not name.isprintable():
        return ''
    return name.strip()[:128]


class Alerter(IAlerter):
    def alert(self, *, plan: Plan, task: Task):
        args: List[str] = []
        args.append('/usr/local/bin/alerter')
        args.append('-title')
        args.append('#{} {}'.format(task.id, task.brief))
        args.append('-sound')
        args.append('default')
        args.append('-subtitle')
        subtitle = '预定于' + plan.trigger_time.strftime('%Y-%m-%d %H:%M:%S') + '触发'
        name = _location_name(plan)
        if name:
            subtitle += ' · 地点：' + name
        args.append(subtitle)
        if isinstance(plan.duration, int) and plan.duration > 0:
            args.extend(['-timeout', str(plan.duration)])
            args.extend(['-message', '展示{}秒后自动关闭'.format(plan.duration)])
        else:
            args.extend(['-message', '需要手动关闭'])
        args.extend(['-group', str(task.id)])
        return subprocess.Popen(args)


class FacadeAlerter(IAlerter):
    """负责发送多种形式的消息的通知类。"""
    def __init__(self, alerter: IAlerter, wechat_alerter: IAlerter):
        self.alerter = alerter
        self.wechat_alerter = wechat_alerter

    def alert(self, *, plan: Plan, task: Task):
        """发送微信消息和桌面通知。"""
        self.wechat_alerter.alert(plan=plan, task=task)
        return self.alerter.alert(plan=plan, task=task)


class ServerChanAlerter(IAlerter):
    """利用 server 酱发送消息的通知类。"""
    def __init__(self, channels: List[str], send_key: str, *, include_location: bool = False):
        self.channels = channels
        self.send_key = send_key
        self.include_location = include_location

    def alert(self, *, plan: Plan, task: Task):
        # server 酱的接口文档：https://sct.ftqq.com/sendkey
        if not isinstance(self.send_key, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,256}', self.send_key):
            return None
        url = 'https://sctapi.ftqq.com/{}.send'.format(self.send_key)
        description = task.brief
        if self.include_location:
            name = _location_name(plan)
            if name:
                # Server 酱的正文支持 Markdown，地点名只作为普通文本显示。
                escaped = re.sub(r'([\\*_`~\[\]])', r'\\\1', html.escape(name))
                description += '\n\n地点：' + escaped
        data = {
            'channel': ','.join(self.channels),
            'desp': description,
            'title': task.brief[:32],  # server 酱的 title 的最大长度为 32。
        }
        try:
            requests.post(url, data=data, timeout=5, allow_redirects=False,
                          headers={'User-Agent': USER_AGENT})
        except requests.exceptions.RequestException:
            # 异常可能包含带有发送密钥的 URL，仍需继续展示桌面提醒。
            return None
        return None
