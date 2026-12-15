import logging
import tempfile
import threading
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import patch

from LDMP.jobs import local_logger


class LocalJobAlgorithmLogTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        patcher = patch.object(
            local_logger.conf.settings_manager,
            "get_value",
            return_value=self._tmp.name,
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._tmp.cleanup)
        self.algo_logger = logging.getLogger(local_logger.ALGORITHM_LOGGER_NAME)
        previous_level = self.algo_logger.level
        self.addCleanup(self.algo_logger.setLevel, previous_level)
        self.algo_logger.setLevel(logging.WARNING)

    def _texts(self, job):
        return [entry["text"] for entry in local_logger.read_local_job_logs(job)]

    def test_concurrent_jobs_only_receive_their_own_algorithm_records(self):
        jobs = [SimpleNamespace(id=uuid.uuid4()) for _ in range(2)]
        both_started = threading.Barrier(3)
        main_logged = threading.Barrier(3)
        first_done = threading.Event()
        levels_after_first = []
        errors = []

        def run(index):
            job = jobs[index]
            try:
                job_logger = local_logger.setup_local_job_logger(job)
                with local_logger.route_algorithm_logs(job, job_logger):
                    both_started.wait(timeout=10)
                    main_logged.wait(timeout=10)
                    self.algo_logger.info("message from job %d", index)
                    if index == 1:
                        first_done.wait(timeout=10)
                        levels_after_first.append(self.algo_logger.level)
                        self.algo_logger.info("job 1 still logging")
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)
            finally:
                if index == 0:
                    first_done.set()

        threads = [threading.Thread(target=run, args=(i,)) for i in range(2)]
        for thread in threads:
            thread.start()
        both_started.wait(timeout=10)
        self.algo_logger.info("message from the main thread")
        main_logged.wait(timeout=10)
        for thread in threads:
            thread.join(timeout=10)

        self.assertEqual(errors, [])
        self.assertEqual(self._texts(jobs[0]), ["message from job 0"])
        self.assertEqual(
            self._texts(jobs[1]), ["message from job 1", "job 1 still logging"]
        )
        self.assertEqual(levels_after_first, [logging.INFO])
        self.assertEqual(self.algo_logger.level, logging.WARNING)
        self.assertFalse(
            any(
                isinstance(h, local_logger._AlgorithmLogRouter)
                for h in self.algo_logger.handlers
            )
        )


if __name__ == "__main__":
    unittest.main()
