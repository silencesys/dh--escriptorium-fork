"""
RunPod's REST API (v2), the few calls we need: create, read, list and
terminate pods, and find the GPU type.

The API key comes from RUNPOD_API_KEY, which only the remote-training worker
and the reaper have. It travels in one request header and nowhere else: not
in errors, logs, a pod's environment, the database or any response.
"""
import logging
import time

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

API = 'https://api.runpod.io/v2'
# the only GPU we rent; its RunPod id is looked up in the catalog
GPU_NAME = 'A5000'
GPU_FALLBACK_ID = 'NVIDIA RTX A5000'
TIMEOUT = 30
RETRIES = 4


class RunPodError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class RunPod:
    def __init__(self, api_key=None):
        key = api_key if api_key is not None else settings.RUNPOD_API_KEY
        if not key:
            raise RunPodError('RUNPOD_API_KEY is not set for this service.')
        self._session = requests.Session()
        self._session.headers['Authorization'] = f'Bearer {key}'
        self._gpu_id = None

    def __repr__(self):
        return '<RunPod client>'

    def _request(self, method, path, expect=(200,), **kwargs):
        last = None
        for attempt in range(RETRIES):
            try:
                response = self._session.request(method, API + path, timeout=TIMEOUT, **kwargs)
            except requests.RequestException as e:
                # the message names the URL, never the headers
                last = RunPodError(f'{method} {path}: {type(e).__name__}')
            else:
                if response.status_code in expect:
                    return response
                last = RunPodError(f'{method} {path}: HTTP {response.status_code} '
                                   f'{response.text[:300]}', status=response.status_code)
                if response.status_code not in (408, 425, 429) and response.status_code < 500:
                    raise last
            time.sleep(min(2 ** attempt, 10))
        raise last

    # ---- pods ------------------------------------------------------------

    def create_pod(self, body, idempotency_key):
        response = self._request('POST', '/pods', expect=(200, 201), json=body,
                                 headers={'Idempotency-Key': idempotency_key})
        return response.json()

    def get_pod(self, pod_id):
        """The pod, or None once it is gone."""
        try:
            return self._request('GET', f'/pods/{pod_id}').json()
        except RunPodError as e:
            if e.status == 404:
                return None
            raise

    def terminate_pod(self, pod_id):
        """Terminates a pod; True when it is gone (or was already)."""
        try:
            self._request('DELETE', f'/pods/{pod_id}', expect=(200, 202, 204))
        except RunPodError as e:
            if e.status != 404:
                raise
        return True

    def list_pods(self):
        pods, cursor = [], None
        while True:
            params = {'limit': 1000}
            if cursor:
                params['cursor'] = cursor
            data = self._request('GET', '/pods', params=params).json()
            pods.extend(data.get('pods') or [])
            pagination = data.get('pagination') or {}
            cursor = pagination.get('nextCursor')
            if not (pagination.get('hasNextPage') and cursor):
                return pods

    # ---- the GPU ---------------------------------------------------------

    def gpu_types(self):
        return self._request('GET', '/catalog/gpus').json().get('gpus') or []

    def gpu_id(self):
        """RunPod's id for the RTX A5000."""
        if self._gpu_id is None:
            try:
                matches = [gpu['id'] for gpu in self.gpu_types()
                           if GPU_NAME in f"{gpu.get('id', '')} {gpu.get('name', '')}"]
            except RunPodError as e:
                logger.warning('GPU catalog unavailable (%s), using %s', e, GPU_FALLBACK_ID)
                matches = []
            self._gpu_id = matches[0] if matches else GPU_FALLBACK_ID
        return self._gpu_id
