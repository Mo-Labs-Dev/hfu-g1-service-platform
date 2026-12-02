import StudioHeader from "@/components/layout/StudioHeader";
import AuthGate from "@/components/auth/AuthGate";

export default function StudioLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <div className="min-h-screen bg-white">
      <AuthGate header={<StudioHeader />}>{children}</AuthGate>
    </div>
  );
}
