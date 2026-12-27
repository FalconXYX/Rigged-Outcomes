import type { ComponentProps } from "react";
import { Button, IconButton } from "@primer/react";
import type { Icon } from "@primer/octicons-react";
import { useMedia } from "./hooks";

type Props = Omit<ComponentProps<"button">, "children" | "aria-label" | "aria-labelledby"> & { children: string; icon: Icon; count?: number };

/** A button at the toolbar's right end: its word, or its icon where the chart takes the phone's form. */
export function ToolButton({ children, icon, count, ...props }: Props) {
  return useMedia("(min-width: 480px)") ? (
    <Button size="small" className="ro-btn" count={count} {...props}>
      {children}
    </Button>
  ) : (
    <IconButton size="small" className="ro-btn" icon={icon} aria-label={children} {...props} />
  );
}
