"use client";

// Interaction -> Greeter: G1 greets visitors it sees with the extra webcam (Logitech C310 on PC2).

import { useCallback, useState } from "react";
import { usePin } from "@/components/studio/usePin";
import GreeterPanel from "@/components/studio/GreeterPanel";

export default function GreeterPage() {
  const { ensurePin, forgetPin, pinDialog } = usePin();
  const [message, setMessage] = useState<{ text: string; error?: boolean } | null>(null);

  const flash = useCallback((text: string, error = false) => {
    setMessage({ text, error });
    setTimeout(() => setMessage(null), 5000);
  }, []);

  return (
    <div className="min-h-[calc(100vh-88px)] bg-[#f7f8f7]">
      <section className="border-b border-[#e0e3e1] bg-white">
        <div className="mx-auto flex max-w-[1400px] flex-wrap items-center gap-4 px-6 py-4 md:px-10">
          <div>
            <div className="h-[3px] w-10 bg-[#009b77]" />
            <h1 className="mt-2 text-[24px] font-bold tracking-[-0.03em] text-[#292f33]">Greeter</h1>
          </div>
          <p className="text-[13px] text-[#657078]">G1 sees visitors with its extra webcam and greets them by itself</p>
        </div>
      </section>
      {message && (
        <div className="mx-auto max-w-[1400px] px-6 pt-4 md:px-10">
          <div className={`rounded border px-4 py-2 text-[13px] font-semibold ${message.error ? "border-[#f0c4c4] bg-[#fdf0f0] text-[#a33]" : "border-[#bfe3d6] bg-[#eaf7f2] text-[#00866a]"}`}>
            {message.text}
          </div>
        </div>
      )}
      <div className="mx-auto max-w-[1400px] px-6 py-6 md:px-10">
        <GreeterPanel ensurePin={ensurePin} forgetPin={forgetPin} flash={flash} />
      </div>
      {pinDialog}
    </div>
  );
}
