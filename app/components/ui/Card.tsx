import type { HTMLAttributes } from "react";

export type CardProps = HTMLAttributes<HTMLElement> & {
  as?: "article" | "div" | "section";
};

export function Card({ as: Element = "div", className, ...props }: CardProps) {
  const classes = ["ui-card", className].filter(Boolean).join(" ");
  return <Element {...props} className={classes} />;
}
