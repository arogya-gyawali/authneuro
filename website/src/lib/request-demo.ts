export const REQUEST_DEMO_EVENT = "authneuro:request-demo";

export function triggerRequestDemo() {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new Event(REQUEST_DEMO_EVENT));
  }
}
