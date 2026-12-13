import { Press, type PressProps } from "./ui/Press";

// Feedback only: the native button retains its normal click and keyboard behavior. The press itself is the kit's
// (ui/Press.tsx); this name stays for the buttons that already use it. New code uses Press, IconButton or Button.
// A plain <button> submits a form by default, and so does this one, as before (Press defaults to type="button").
export function GentleButton(props: PressProps) {
  return <Press {...props} type={props.type ?? "submit"} />;
}
