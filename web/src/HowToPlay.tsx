import { Modal } from "./common";

const STEPS: [string, string][] = [
  ["One team hides.", "They get a head start, travel somewhere on the map, and pick a hiding place inside a small circle."],
  ["Everyone else asks questions.", "“Are you within 5 miles of me?” “Is your nearest park the same as mine?” The hider has to answer truthfully."],
  ["Each answer shrinks the map.", "The game shades the places the hider can't be. You travel towards what's left and ask again."],
  ["The hider fights back.", "Every answer earns them cards: extra time, or curses that slow you down."],
  ["Find them.", "Reach the hider's circle and look around for them. When you spot them, the hider taps “Found me”."],
  ["Swap.", "Each team gets a turn to hide. The longest time hidden wins."],
];

export function HowToPlay({ onClose }: { onClose: () => void }) {
  return (
    <Modal onClose={onClose} className="howto">
      <span className="eyebrow">How to play</span>
      <ol>{STEPS.map(([head, text]) => <li key={head}><b>{head}</b> {text}</li>)}</ol>
      <p className="small muted">Playing outside? Bring a charged phone, follow traffic and transit rules, and stay in public places.</p>
      <button className="primary" onClick={onClose}>Got it</button>
    </Modal>
  );
}
