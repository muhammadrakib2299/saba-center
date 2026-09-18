import { useEffect } from "react";
import { Button, ToastProvider, useToast } from "tgsell-ui";

function RaiseSomeToasts() {
  const toast = useToast();
  useEffect(() => {
    toast.info("Prices synced", "TG-LioN's channel, 67 countries.");
    toast.error("TG GET refused 2 accounts", "+998 90 ••• •• 02 and +49 151 •••• 1234 are already registered there.");
    toast.success("Sold 12 accounts to TG GET", "$16.80 quoted. Waiting on the buyer to confirm.");
  }, [toast]);
  return <Button onClick={() => toast.success("Note saved")}>Save the note</Button>;
}

/** Top right. Success leaves after 4.5s, errors stay 20s; a toast is never the only place
 *  something is said. `useToast()` works anywhere under the provider. */
export const Stack = () => (
  <ToastProvider>
    <div className="p-2">
      <RaiseSomeToasts />
    </div>
  </ToastProvider>
);
