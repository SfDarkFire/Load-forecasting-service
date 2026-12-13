export function positive(value, name) {
  const number = Number(value);
  if (!Number.isFinite(number) || number <= 0) {
    throw new Error(`${name}: требуется положительное число`);
  }
  return number;
}

export function steps(start, end, increment) {
  if (end < start) throw new Error('END_RPS меньше START_RPS');
  const count = Math.floor((end - start) / increment) + 1;
  return Array.from({ length: count }, (_, i) => start + i * increment);
}

export function schedule(rates, seconds, compression) {
  if (!Array.isArray(rates) || !rates.length ||
      rates.some(rate => !Number.isFinite(rate) || rate < 0)) {
    throw new Error('rate_rps: нужен непустой массив неотрицательных чисел');
  }
  const durationMs = Math.round(1000 * positive(seconds, 'step_model_seconds') /
    positive(compression, 'TIME_COMPRESSION'));
  if (durationMs < 1) throw new Error('Длительность этапа меньше 1 мс');

  // При timeUnit=1s k6 принимает только целые значения target.
  const stages = [];
  function hold(target, ms) {
    if (!ms) return;
    if (stages.length && stages[stages.length - 1].target !== target) {
      stages.push({ duration: '0s', target });
    }
    stages.push({ duration: ms + 'ms', target });
  }
  for (const rate of rates) {
    const low = Math.floor(rate);
    const highMs = Math.round((rate - low) * durationMs);
    hold(low, durationMs - highMs);
    hold(low + 1, highMs);
  }
  return { stages, durationMs, count: rates.length };
}
