export function Group({ title, children }: any) {
  return <section className="sect"><span className="eyebrow">{title}</span>{children}</section>;
}

export function Seg({ value, options, onChange }: { value: string; options: [string, string][]; onChange: (v: string) => void }) {
  return <div className="seg">{options.map(([k, label]) => <button key={k} type="button" className={value === k ? "on" : ""} onClick={() => onChange(k)}>{label}</button>)}</div>;
}
