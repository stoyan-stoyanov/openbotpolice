import { toast } from "sonner";

/** A short message at the bottom of the window. */
export const notify = {
  success: (text: string) => void toast.success(text),
  error: (text: string) => void toast.error(text),
  info: (text: string) => void toast.info(text),
};
