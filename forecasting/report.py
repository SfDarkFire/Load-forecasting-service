"""Автономный отчёт по результатам скользящей оценки."""

import hashlib
from pathlib import Path

import pandas as pd
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from stand.config import ROOT
from stand.report import encode, read_json

from .config import DAY, ForecastConfig

ENV = Environment(
    loader=FileSystemLoader(ROOT / "forecasting/templates"),
    autoescape=True,
    undefined=StrictUndefined,
)
NAMES = {
    "persistence": "Последнее значение",
    "seasonal_naive": "Сутки назад",
    "moving_avg_15": "Среднее за 15 минут",
    "lgbm": "LightGBM",
}


def number(value: float, percent: bool = False) -> str:
    if pd.isna(value):
        return "—"
    return f"{value * (100 if percent else 1):,.2f}".replace(",", "\u202f").replace(".", ",")


def report(series: Path, config: ForecastConfig) -> Path:
    directory = ROOT / config.results_dir / series.stem
    meta = read_json(ROOT / config.models_dir / series.stem / "model_meta.json")
    saved = ForecastConfig.model_validate(meta["config"])
    scores = pd.read_csv(directory / "metrics_by_window.csv")
    horizons = pd.read_csv(directory / "metrics_by_horizon.csv")
    summary = pd.read_csv(directory / "metrics_summary.csv")
    predictions = pd.read_csv(directory / "predictions_window3.csv")
    warnings = []
    if len(pd.read_csv(series)) < saved.split.test_days[-1] * DAY:
        warnings.append("Ряд короче периода оценки. Проверьте исходные данные.")
    if hashlib.sha256(series.read_bytes()).hexdigest() != meta["series_sha256"]:
        warnings.append(
            "Контрольная сумма ряда изменилась. Таблицы относятся к сохранённой оценке."
        )
    for window, rows in scores.groupby("window"):
        excluded = int(rows.mape_excluded.max())
        if excluded:
            warnings.append(
                f"Окно {window}. Из MAPE каждого метода исключено пар с нулевым фактом: {excluded}."
            )
        if rows.mape_note.notna().any():
            warnings.append(f"Окно {window}. Доля нулей превышает 5 %, MAPE не рассчитана.")
    if horizons.mape_note.notna().any():
        warnings.append("На отдельных горизонтах более 5 % нулей. Для них MAPE не рассчитана.")
    charts = [(f"Прогноз на {h} минут", f"forecast_h{h}") for h in (5, 15) if h <= saved.horizon]
    charts.extend(
        [
            ("Средняя абсолютная ошибка по горизонтам", "mae_by_horizon"),
            ("Распределение ошибок", "errors"),
            ("Важность признаков LightGBM", "importance_gain"),
        ]
    )
    html = ENV.get_template("forecast_report.html.j2").render(
        name=series.stem,
        cfg=saved,
        meta=meta,
        number=number,
        names=NAMES,
        warnings=warnings,
        pairs=len(predictions),
        origins=predictions.t.nunique(),
        scores=scores.to_dict("records"),
        summary=summary.to_dict("records"),
        details=[
            (i, part.sort_values("h", kind="stable").to_dict("records"))
            for i, part in horizons.groupby("window")
        ],
        charts=[
            (title, encode((directory / f"{stem}.png").read_bytes())) for title, stem in charts
        ],
    )
    out = directory / "forecast_report.html"
    out.write_text(html, encoding="utf-8")
    return out
