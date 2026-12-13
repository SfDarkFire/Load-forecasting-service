import { optionsFor, request } from './common.js';
import { schedule } from './stages.js';

const profile = JSON.parse(open(__ENV.PROFILE || '/profiles/m2.json'));
const plan = schedule(profile.rate_rps, profile.step_model_seconds, __ENV.TIME_COMPRESSION ?? 10);
export const options = optionsFor(plan);

export default function () {
  request(plan);
}
