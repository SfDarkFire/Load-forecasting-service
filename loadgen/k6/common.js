import exec from 'k6/execution';
import http from 'k6/http';
import { positive } from './stages.js';

const url = (__ENV.BASE_URL || 'http://nginx:80').replace(/\/$/, '') + '/work';
const expected = http.expectedStatuses(200);

export function optionsFor(plan) {
  return {
    discardResponseBodies: true,
    scenarios: {
      load: {
        executor: 'ramping-arrival-rate',
        timeUnit: '1s',
        startRate: plan.stages[0].target,
        stages: plan.stages,
        preAllocatedVUs: positive(__ENV.PRE_ALLOCATED_VUS ?? 200, 'PRE_ALLOCATED_VUS'),
        maxVUs: positive(__ENV.MAX_VUS ?? 2000, 'MAX_VUS'),
      },
    },
  };
}

export function request(plan) {
  const elapsed = Date.now() - exec.scenario.startTime;
  const stage = Math.min(plan.count, 1 + Math.floor(elapsed / plan.durationMs));
  http.get(url, {
    timeout: (__ENV.REQUEST_TIMEOUT_S || 5) + 's',
    redirects: 0,
    responseCallback: expected,
    tags: { stage: String(stage) },
  });
}
