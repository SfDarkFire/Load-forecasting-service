import { optionsFor, request } from './common.js';
import { positive, schedule, steps } from './stages.js';

const rates = steps(
  positive(__ENV.START_RPS ?? 5, 'START_RPS'),
  positive(__ENV.END_RPS ?? 100, 'END_RPS'),
  positive(__ENV.STEP_RPS ?? 5, 'STEP_RPS'),
);
const plan = schedule(rates, positive(__ENV.STEP_SECONDS ?? 30, 'STEP_SECONDS'), 1);
export const options = optionsFor(plan);

export default function () {
  request(plan);
}
