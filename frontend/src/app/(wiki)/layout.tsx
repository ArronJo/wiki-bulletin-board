import { WikiShell } from "@/components/WikiShell";

export default function WikiLayout({ children }: LayoutProps<"/">) {
  return <WikiShell>{children}</WikiShell>;
}
