import { useMe } from "../auth";
/** The name recorded with a confirmation or a design: the signed-in person (the server also records who made each request). Empty when nobody is identified. */
export function useWho(): string {
  const { data } = useMe();
  return (data?.user?.display_name || data?.user?.username || "").trim();
}
