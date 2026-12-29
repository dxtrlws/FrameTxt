// Activity is two pages, Queue and History, with this at the top of both to go from one to the other.
import { Segmented } from "../components/ui/segmented";
import { navigate } from "../router";

export function ActivitySwitch({ at }: { at: "/queue" | "/history" }) {
  return (
    <Segmented
      label="Activity"
      value={at}
      onChange={(to) => navigate(to)}
      options={[
        { value: "/queue", label: "Queue" },
        { value: "/history", label: "History" },
      ]}
      className="self-start"
    />
  );
}
