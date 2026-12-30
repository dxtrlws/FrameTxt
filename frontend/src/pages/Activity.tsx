// Activity: what FrameTxt is doing (/queue, "Now") and what it has done (/history), as two tabs of one page.
import { useState } from "react";
import { navigate } from "../router";
import { TabHeader } from "../ui";
import { History } from "./History";
import { Queue } from "./Queue";

type Tab = "/queue" | "/history";

export function Activity({ at, onChanged }: { at: Tab; onChanged: () => void }) {
  const [corner, setCorner] = useState<HTMLElement | null>(null);
  return (
    <div className="flex flex-col gap-7 px-4 pt-5 pb-10 md:px-8 md:pt-8">
      <TabHeader<Tab>
        title="Activity"
        tab={at}
        tabs={[
          { value: "/queue", label: "Now" },
          { value: "/history", label: "History" },
        ]}
        onTab={(to) => navigate(to)}
        setCorner={setCorner}
      />
      {at === "/history" ? <History corner={corner} /> : <Queue corner={corner} onChanged={onChanged} />}
    </div>
  );
}
