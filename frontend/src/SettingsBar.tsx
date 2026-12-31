import { type FieldStates, type SessionSettings, type SettingKey, SETTING_KEYS } from "./sessionSettings";

interface Props {
  states: FieldStates;
  value: SessionSettings;
  onChange: (key: SettingKey, value: string) => void;
}

// A wrapping row of labelled selects next to the composer. "Default" sends nothing. A select that
// cannot apply is disabled and says why in its tooltip.
export function SettingsBar({ states, value, onChange }: Props) {
  return (
    <div className="settings-bar" data-testid="settings-bar">
      {SETTING_KEYS.map((key) => {
        const { label, choices, disabledReason } = states[key];
        return (
          <label key={key} className="settings-field" title={disabledReason || undefined}>
            <span className="settings-label">{label}</span>
            <select
              data-testid={`setting-${key}`} value={value[key]} disabled={Boolean(disabledReason)}
              title={disabledReason || undefined} onChange={(e) => onChange(key, e.target.value)}
            >
              <option value="">Default</option>
              {choices.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
            </select>
          </label>
        );
      })}
    </div>
  );
}
