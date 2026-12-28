import type { InputHTMLAttributes, ReactNode } from "react";

export type FormFieldControlProps = Pick<
  InputHTMLAttributes<HTMLInputElement>,
  "id" | "required" | "aria-describedby" | "aria-invalid"
>;

export type FormFieldProps = {
  id: string;
  label: string;
  description?: string;
  error?: string;
  required?: boolean;
  className?: string;
  children: (controlProps: FormFieldControlProps) => ReactNode;
};

export function FormField({
  id,
  label,
  description,
  error,
  required = false,
  className,
  children,
}: FormFieldProps) {
  const descriptionId = description ? `${id}-description` : undefined;
  const errorId = error ? `${id}-error` : undefined;
  const describedBy = [descriptionId, errorId].filter(Boolean).join(" ") || undefined;
  const classes = ["ui-form-field", className].filter(Boolean).join(" ");

  return (
    <div className={classes}>
      <label className="ui-form-field-label" htmlFor={id}>
        {label}
        {required && <span className="ui-form-field-required">Required</span>}
      </label>
      {children({
        id,
        required,
        "aria-describedby": describedBy,
        "aria-invalid": error ? true : undefined,
      })}
      {description && (
        <p className="ui-form-field-description" id={descriptionId}>
          {description}
        </p>
      )}
      {error && (
        <p className="ui-form-field-error" id={errorId}>
          {error}
        </p>
      )}
    </div>
  );
}
