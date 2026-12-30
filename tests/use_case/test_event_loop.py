from datetime import datetime
import unittest
from unittest.mock import Mock, patch

from fledgling.app.entity.location import ILocationRepository, Location, LocationRepositoryError
from fledgling.app.entity.plan import IPlanRepository, Plan
from fledgling.app.entity.task import ITaskRepository
from fledgling.app.use_case.event_loop import EventLoopUseCase, IAlerter, IParams
from fledgling.gateway.nest_gateway import NetworkError
from fledgling.repository.location import NestLocationRepository


class ReminderLocationTestCase(unittest.TestCase):
    def setUp(self):
        self.locations = Mock(spec=ILocationRepository)
        self.configured = Location.new(id_=1, name='自习室')
        self.locations.find.return_value = [self.configured]
        self.plans = Mock(spec=IPlanRepository)
        self.params = Mock(spec=IParams)
        self.params.get_location_name.return_value = self.configured.name
        self.params.get_do_not_disturb_begin_time.return_value = None
        self.alerter = Mock(spec=IAlerter)
        self.loop = EventLoopUseCase(
            alerter=self.alerter, location_repository=self.locations,
            do_not_disturb_service=Mock(), params=self.params,
            plan_repository=self.plans, task_repository=Mock(spec=ITaskRepository),
        )

    def run_once(self, location_id):
        self.plans.pop.return_value = Plan.new(
            location_id=location_id, task_id=7, trigger_time=datetime(2025, 3, 19, 9),
        )
        with patch('fledgling.app.use_case.event_loop.time.sleep', side_effect=StopIteration):
            with self.assertRaises(StopIteration):
                self.loop.run()
        self.alerter.alert.assert_called_once()
        return self.alerter.alert.call_args[1]['plan'].location

    def test_reuse_matching_location(self):
        self.assertIs(self.run_once(1), self.configured)
        self.locations.get.assert_not_called()
        self.plans.pop.assert_called_once_with(location_id=1)

    def test_default_plan_uses_its_own_location(self):
        location = Location.new(id_=2, name='阅览室')
        self.locations.get.return_value = location
        self.assertIs(self.run_once(2), location)
        self.locations.get.assert_called_once_with(id_=2)

    def test_no_device_filter(self):
        self.params.get_location_name.return_value = ''
        self.locations.get.return_value = self.configured
        self.assertIs(self.run_once(1), self.configured)
        self.locations.find.assert_not_called()
        self.plans.pop.assert_called_once_with(location_id=None)

    def test_no_plan_location(self):
        self.assertIsNone(self.run_once(None))
        self.locations.get.assert_not_called()

    def test_non_numeric_id_is_not_queried(self):
        self.assertIsNone(self.run_once('invalid'))
        self.locations.get.assert_not_called()

    def test_missing_location(self):
        self.locations.get.return_value = None
        self.assertIsNone(self.run_once(2))
        self.locations.get.assert_called_once_with(id_=2)

    def test_malformed_location_response_still_alerts(self):
        client = Mock()
        client.request.return_value.json.side_effect = ValueError()
        self.params.get_location_name.return_value = None
        self.loop.location_repository = NestLocationRepository(nest_client=client)
        self.assertIsNone(self.run_once(2))
        self.assertGreater(client.request.call_args[1]['timeout'], 0)

    def test_location_timeout_still_alerts(self):
        client = Mock()
        client.request.side_effect = TimeoutError()
        self.params.get_location_name.return_value = None
        self.loop.location_repository = NestLocationRepository(nest_client=client)
        self.assertIsNone(self.run_once(2))
        client.request.assert_called_once()

    def test_mismatched_response_is_ignored(self):
        self.locations.get.return_value = self.configured
        self.assertIsNone(self.run_once(2))

    def test_lookup_failure_does_not_drop_the_reminder(self):
        for error in (LocationRepositoryError(), NetworkError()):
            with self.subTest(error=type(error)):
                self.alerter.reset_mock()
                self.locations.get.side_effect = error
                self.assertIsNone(self.run_once(2))
                self.locations.get.assert_called_with(id_=2)
