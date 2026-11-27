import { formatDelta, formatMoney } from "../../lib/format";

interface Props { value: string; places?: number }

export function Money({ value, places = 2 }: Props) {
  return <span className="ui-number">{formatMoney(value, places)}</span>;
}

export function Delta({ value, places = 2 }: Props) {
  const result = formatDelta(value, places);
  return <span className={`ui-number ui-delta ui-value-${result.tone}`}>
    {result.arrow && <span aria-hidden="true">{result.arrow}</span>}<span>{result.text}</span>
  </span>;
}