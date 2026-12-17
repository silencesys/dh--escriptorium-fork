import logging
import time

from django.core.management.base import BaseCommand
from escr_custom.remote.reaper import reap

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = ('Terminates RunPod pods no running training owns and ends trainings their '
            'worker lost (see escr_custom/remote/reaper.py).')

    def add_arguments(self, parser):
        parser.add_argument('--loop', type=int, default=0, metavar='SECONDS',
                            help='Run again every SECONDS (default: once).')

    def handle(self, *args, loop=0, **options):
        while True:
            try:
                for line in reap():
                    self.stdout.write(line)
            except Exception:  # keep watching: the next pass may succeed
                logger.exception('Reaper pass failed')
                if not loop:
                    raise
            if not loop:
                return
            time.sleep(loop)
