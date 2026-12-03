export type Role = "Commuter hub" | "Residential source" | "Mixed";
export type Label = "surplus" | "deficit" | "balanced" | "spare";
export type LiveLabel = "Will run out" | "Will fill up" | "Has spare" | "Leave alone";
export type Model = "hist" | "gbm";
export type Mode = "rider" | "van" | "commute";
export type Source = "live" | "replay";
export type Tab = "plan" | "activity" | "evidence";

export interface LatLng {
  lat: number;
  lng: number;
}

export interface Station extends LatLng {
  id: string;
  name: string;
  role: Role;
  total_departures: number;
}

export interface StationState {
  id: string;
  forecast_net: number;
  forecast_dep: number;
  forecast_arr: number;
  need: number;
  label: Label;
  actual_net: number | null;
  /** Live mode only: current inventory from the GBFS feed. */
  bikes?: number | null;
  docks?: number | null;
  capacity?: number | null;
  expected_bikes?: number | null;
  usable?: boolean;
  excluded_reason?: string | null;
}

export interface StateResponse {
  as_of?: string;
  as_of_label?: string;
  at: string;
  window: number;
  model_requested: Model;
  model_used: Model;
  gbm_available: boolean;
  has_actual: boolean;
  threshold: number;
  counts: Record<"surplus" | "deficit" | "balanced", number>;
  stations: StationState[];
  source?: Source;
  feed_age_s?: number;
  excluded_stations?: number;
  sources_used?: SourceNote[];
  sources_excluded?: SourceNote[];
}

export interface CheckInfo {
  code: string;
  severity: "block" | "warn";
  message: string;
  direction: "both" | "pickup" | "dropoff";
}

export interface LiveNow {
  bikes: number;
  ebikes: number;
  docks_free: number;
  out_of_service: number;
  bikes_disabled: number;
  docks_disabled: number;
  capacity: number;
  usable_slots: number;
  unaccounted: number;
}

export interface LiveProjection {
  prob_empty: number;
  prob_full: number;
  empty_time: string | null;
  full_time: string | null;
  expected_departures: number;
  expected_arrivals: number;
  missed_pickups: number;
  missed_returns: number;
  expected_end: number;
}

export interface PaceInfo {
  value: number;
  source: "live" | "typical";
  reason: string;
  label: string;
  coverage_minutes: number;
}

export interface LiveStationSummary {
  id: string;
  name: string;
  lat: number;
  lng: number;
  role: Role | null;
  label: LiveLabel;
  urgent: boolean;
  chip: string;
  reason: string;
  needed_bikes: number;
  docks_to_free: number;
  spare_bikes: number;
  now: LiveNow;
  checks: CheckInfo[];
  has_history: boolean;
  forecast_source: string;
  projection: LiveProjection | null;
}

export interface LiveState {
  source: "live";
  mode: "live";
  as_of: string;
  as_of_label: string;
  day_type: string;
  forecast_source: string;
  pace: PaceInfo;
  counts: Record<LiveLabel, number>;
  feed_age_s: number;
  excluded_stations: number;
  stations: LiveStationSummary[];
}

export interface LiveStationCard extends LiveStationSummary {
  as_of: string;
  as_of_label: string;
  pace: PaceInfo;
  series?: { times: string[]; mean: number[]; p10: number[]; p90: number[]; empty_line: number; full_line: number };
  actual_today: { t: string; bikes: number }[];
}

export interface SourceNote {
  id: string;
  title: string;
  reason: string;
}

export interface Step {
  kind: "walk" | "ride" | "drive";
  from: string | null;
  to: string;
  km: number;
  minutes: number;
  bikes: number;
  from_need_before: number | null;
  to_need_before: number;
  from_name: string | null;
  to_name: string;
}

export interface Totals {
  moves: number;
  km: number;
  minutes: number;
  walk_km: number;
  ride_km: number;
  bikes_fixed: number;
  useful_on_actual?: number;
  missed_trips_avoided?: number;
  baseline_minutes?: number;
  trip_minutes?: number;
  extra_minutes?: number;
}

export interface PlanAlt {
  name: string;
  steps: Step[];
  totals: Totals;
}

export interface PlanResponse {
  mode: Mode;
  model_used: Model;
  at: string;
  window: number;
  start: LatLng;
  end?: LatLng;
  has_actual: boolean;
  steps: Step[];
  totals: Totals;
  comparison: PlanAlt | null;
  explanation: string[];
  empty_reason: string | null;
  as_of?: string;
  as_of_label?: string;
  reliability?: { level: "higher" | "medium" | "low"; note: string };
  source?: Source;
  feed_age_s?: number;
  sources_used?: SourceNote[];
  sources_excluded?: SourceNote[];
}

export interface PlanRequest extends LatLng {
  at: string;
  window: number;
  model: Model;
  mode: Mode;
  moves: number;
  max_walk_km: number;
  van_capacity: number;
  source: Source;
  end_lat?: number;
  end_lng?: number;
  extra_min?: number;
}

export interface GeocodeResult extends LatLng {
  id: string;
  name: string;
  score: number;
  source: "alias" | "tfidf";
  confident: boolean;
}

export interface GeocodeResponse {
  results: GeocodeResult[];
  confident: boolean;
  note: string | null;
}

export interface HourFlow {
  hour: number;
  dep: number;
  arr: number;
  net: number;
}

export interface Profile {
  id: string;
  name: string;
  role: Role;
  weekday: HourFlow[];
  offday: HourFlow[];
  daily_departures: { date: string; dep: number }[];
}

export interface DailyPoint {
  date: string;
  trips: number;
  dow: number;
  offday: boolean;
  gbm_trips: number | null;
}

export interface SystemResponse {
  daily: DailyPoint[];
  hourly: { hours: number[]; weekday: number[]; offday: number[] };
}

export interface DayResponse {
  date: string;
  net: Record<string, number[]>;
  system_trips: number[];
}

export type Evidence = Record<string, unknown>;
