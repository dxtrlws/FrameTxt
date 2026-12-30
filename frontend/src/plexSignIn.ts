import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";

/** Signing in with a Plex account in a window of its own. `signIn` is true once it's approved; FrameTxt then has the
 * account's sign-in. `authUrl` is for a link, when the window didn't open. */
export function usePlexSignIn(setError: (e: string | null) => void) {
  const [waiting, setWaiting] = useState(false);
  const [authUrl, setAuthUrl] = useState<string | null>(null);
  const cancelled = useRef(false);

  useEffect(() => {
    cancelled.current = false;
    return () => void (cancelled.current = true);
  }, []);

  const signIn = async (): Promise<boolean> => {
    setError(null);
    // Open the window straight away so pop-up blockers allow it, then point it at Plex.
    const popup = window.open("", "frametxt-plex", "width=620,height=760");
    setWaiting(true);
    try {
      const pin = await api.post<{ id: number; auth_url: string }>("/api/plex/pin");
      setAuthUrl(pin.auth_url);
      if (popup) popup.location.href = pin.auth_url;
      const deadline = Date.now() + 5 * 60_000;
      while (!cancelled.current && Date.now() < deadline) {
        await new Promise((r) => setTimeout(r, 2000));
        const res = await api.get<{ authorized: boolean }>(`/api/plex/pin/${pin.id}`);
        if (res.authorized) {
          popup?.close();
          setWaiting(false);
          return !cancelled.current;
        }
      }
      if (!cancelled.current) setError("The Plex sign-in timed out. Try again.");
    } catch (e) {
      popup?.close();
      if (!cancelled.current) setError(e instanceof ApiError ? e.message : "Sign-in failed.");
    }
    setWaiting(false);
    return false;
  };

  return { signIn, waiting, authUrl };
}
