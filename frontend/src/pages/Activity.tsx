// Activity: what FrameTxt is doing (/queue, "Now") and what it has done (/history), as two tabs of one page.
import { useState } from "react";
import { Segmented } from "../components/ui/segmented";
import { navigate } from "../router";
import { History } from "./History";
import { Queue } from "./Queue";

type Tab = "/queue" | "/history";

export function Activity({ at, onChanged }: { at: Tab; onChanged: () => void }) {
  // The tab's own button goes in the header, next to the tabs. The header itself stays when the tab changes, so the
  // keyboard keeps its place.
  const [corner, setCorner] = useState<HTMLElement | null>(null);
  return (
    <div className="flex flex-col gap-7 px-4 pt-5 pb-10 md:px-8 md:pt-8">
      <div className="flex flex-wrap items-center gap-4">
        <h1 className="font-display text-[30px] leading-9 font-extrabold tracking-[-0.035em] md:text-[36px] md:leading-10">Activity</h1>
        <Segmented<Tab>
          label="Activity"
          value={at}
          onChange={(to) => navigate(to)}
          options={[
            { value: "/queue", label: "Now" },
            { value: "/history", label: "History" },
          ]}
          className="max-md:order-last max-md:w-full max-md:*:flex-1"
        />
        <div ref={setCorner} className="ml-auto flex min-h-9 items-center" />
      </div>
      {at === "/history" ? <History corner={corner} /> : <Queue corner={corner} onChanged={onChanged} />}
    </div>
  );
}
