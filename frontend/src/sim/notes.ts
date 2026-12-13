/* Text the simulated-plant pages share with their Details page. */

/** What to watch for each fault. The simulator's own settings decide what happens. */
export const WATCH: Record<string, { effect: string; end: string; ai: string }> = {
  grid_line_a: { effect: 'Circuit B takes the transfer. Check loading and trip timing on Grid.', end: 'Restore both circuits', ai: 'Grid simulation' },
  grid_line_b: { effect: 'Circuit A takes the transfer. Check loading and trip timing on Grid.', end: 'Restore both circuits', ai: 'Grid simulation' },
  grid_station: { effect: 'All three feeder groups lose supply.', end: 'Clear the outage', ai: 'Grid simulation' },
  grid_industrial: { effect: 'Industrial demand loses supply.', end: 'Clear the outage', ai: 'Grid simulation' },
  grid_residential: { effect: 'Residential demand loses supply.', end: 'Clear the outage', ai: 'Grid simulation' },
  grid_commercial: { effect: 'Commercial demand loses supply.', end: 'Clear the outage', ai: 'Grid simulation' },
  tube_leak: { effect: 'Steam is lost: more feedwater than steam, drum level falls. Grows over 15 min.', end: 'Clear it, or maintenance on the boiler', ai: 'Reads like boiler wear' },
  bearing_wear: { effect: 'Turbine vibration and bearing temperature rise. Grows over 15 min.', end: 'Clear it, or maintenance on the turbine', ai: 'Reads like turbine wear' },
  condenser_fouling: { effect: 'Condenser pressure rises. Grows over 15 min.', end: 'Clear it, or maintenance on the condenser', ai: 'Reads like condenser wear' },
  mill_blockage: { effect: 'Less coal reaches the boiler, steam pressure falls. Grows over 5 min.', end: 'Clear it, or maintenance on the mill', ai: 'Not in the training data' },
  sensor_drift: { effect: 'The steam temperature shows up to 25 °C too low, so spray is cut back. Grows over 10 min.', end: 'Clear it', ai: 'Not in the training data' },
  stuck_governor: { effect: 'The turbine valve stays where it is; load no longer follows.', end: 'Clear it, or maintenance on the turbine', ai: 'Not in the training data' },
  stuck_feedwater: { effect: 'The feedwater valve stays where it is; drum level drifts when the load moves.', end: 'Clear it, or maintenance on the pump', ai: 'Not in the training data' },
  load_rejection: { effect: 'The generator breaker opens at once and the turbine speeds up.', end: 'Happens once; synchronise again with a start', ai: 'The AI does not read a unit off the grid' },
}

export const VERDICT: Record<string, { label: string; text: string }> = {
  PASSED: { label: 'AI passed', text: 'On unseen simulated lives it beat both baselines and its range held, also with wear rates outside the training range.' },
  PASSED_INSIDE_RANGE: { label: 'AI passed inside the training range only', text: 'On unseen simulated lives it beat both baselines and its range held. With wear rates outside the training range it did not pass: see ‘other wear range’.' },
  FAILED: { label: 'Hours baseline', text: 'The AI did not pass its declared test for this machine, so the estimate comes from the machine hours alone.' },
}

export const PLANT_NOTE = 'Tuned to the real file’s coal, steam flow, pressure, O₂ and steam temperature against load. Turbine speed, condenser vacuum, cooling-water temperature and drum level have no real data to check against. Wear and its symptoms are assumptions.'
