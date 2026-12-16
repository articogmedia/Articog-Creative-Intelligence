import argparse
from getpass import getpass
import json
from pathlib import Path
import re

from sqlalchemy import select

from app.db.init_db import initialize_database
from app.db.models import OutcomeRecord, User
from app.db.session import SessionLocal
from app.schemas.reviews import UserRole
from app.services.auth import hash_password, normalize_email
from app.services.retention import cleanup_expired_assets


_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def create_user(args: argparse.Namespace) -> None:
    email = normalize_email(args.email)
    workspace_id = args.workspace_id.strip()
    display_name = args.name.strip()
    if not _EMAIL_PATTERN.fullmatch(email):
        raise SystemExit("A valid email address is required.")
    if not workspace_id or len(workspace_id) > 128:
        raise SystemExit("Workspace ID must be between 1 and 128 characters.")
    if not display_name or len(display_name) > 160:
        raise SystemExit("Display name must be between 1 and 160 characters.")

    password = getpass("Password (minimum 12 characters): ")
    confirmation = getpass("Confirm password: ")
    if len(password) < 12:
        raise SystemExit("Password must be at least 12 characters.")
    if password != confirmation:
        raise SystemExit("Passwords do not match.")

    initialize_database()
    with SessionLocal() as session:
        existing = session.scalar(
            select(User.id).where(User.email == email)
        )
        if existing is not None:
            raise SystemExit("A user with this email already exists.")
        user = User(
            workspace_id=workspace_id,
            email=email,
            display_name=display_name,
            password_hash=hash_password(password),
            role=args.role,
        )
        session.add(user)
        session.commit()
        print(f"Created {user.role} account {user.email} in workspace {workspace_id}.")


def purge_expired_assets(args: argparse.Namespace) -> None:
    initialize_database()
    with SessionLocal() as session:
        result = cleanup_expired_assets(session, dry_run=not args.apply)
    print(
        json.dumps(
            {
                "dry_run": result.dry_run,
                "candidate_count": len(result.candidates),
                "deleted_count": result.deleted_count,
                "asset_ids": [candidate.asset_id for candidate in result.candidates],
            },
            indent=2,
        )
    )


def evaluate(args: argparse.Namespace) -> None:
    from app.services.pilot_evaluation import (
        PilotEvaluationError,
        compare_pilot_providers,
        evaluate_pilot,
    )

    try:
        if args.compare_providers:
            if args.dry_run:
                raise PilotEvaluationError(
                    "--compare-providers cannot be combined with --dry-run."
                )
            result = compare_pilot_providers(
                Path(args.manifest),
                runs=args.runs,
                output_dir=Path(args.out),
                tolerance_seconds=args.tolerance_seconds,
                feedback_path=Path(args.feedback_csv) if args.feedback_csv else None,
            )
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return
        result = evaluate_pilot(
            Path(args.manifest),
            runs=args.runs,
            output_dir=Path(args.out),
            tolerance_seconds=args.tolerance_seconds,
            dry_run=args.dry_run,
            feedback_path=Path(args.feedback_csv) if args.feedback_csv else None,
        )
    except PilotEvaluationError as error:
        raise SystemExit(str(error)) from error
    print(json.dumps(result, indent=2, ensure_ascii=False))


def learning(args: argparse.Namespace) -> None:
    from app.services.learning import (
        LearningRecord,
        build_learning_report,
        write_learning_report,
    )

    initialize_database()
    with SessionLocal() as session:
        rows = session.scalars(
            select(OutcomeRecord)
            .where(OutcomeRecord.consent.is_(True))
            .order_by(OutcomeRecord.observed_at, OutcomeRecord.id)
        ).all()
        report = build_learning_report(
            (
                LearningRecord(
                    creative_version_hash=row.creative_version_hash,
                    client_id=row.client_id,
                    platform_account=row.platform_account,
                    goal=row.goal,
                    observation_horizon=row.observation_horizon,
                    spend=row.spend,
                    audience=row.audience,
                    metric_name=row.metric_name,
                    value_json=row.value_json,
                    observed_at=row.observed_at,
                    consent=row.consent,
                )
                for row in rows
            ),
            minimum_independent_outcomes=args.minimum,
        )
    destination = Path(args.out)
    write_learning_report(report, destination)
    print(
        json.dumps(
            {
                "independent_consented_outcomes": report.independent_outcomes,
                "prediction_available": report.prediction_available,
                "report_path": str(destination),
            },
            ensure_ascii=False,
        )
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    create_user_command = commands.add_parser(
        "create-user",
        help="Create an account. No public sign-up endpoint is provided.",
    )
    create_user_command.add_argument("--workspace-id", required=True)
    create_user_command.add_argument("--email", required=True)
    create_user_command.add_argument("--name", required=True)
    create_user_command.add_argument(
        "--role",
        choices=[role.value for role in UserRole],
        default=UserRole.EDITOR.value,
    )
    create_user_command.set_defaults(handler=create_user)

    purge_command = commands.add_parser(
        "purge-expired-assets",
        help="Preview expired assets; pass --apply to delete their content.",
    )
    purge_mode = purge_command.add_mutually_exclusive_group()
    purge_mode.add_argument("--dry-run", action="store_true", default=True)
    purge_mode.add_argument("--apply", action="store_true")
    purge_command.set_defaults(handler=purge_expired_assets)

    evaluate_command = commands.add_parser(
        "evaluate",
        help="Evaluate a pilot manifest against reviewer annotations.",
    )
    evaluate_command.add_argument("--manifest", required=True)
    evaluate_command.add_argument("--runs", type=int, default=3)
    evaluate_command.add_argument("--out", default="./pilot_results")
    evaluate_command.add_argument("--tolerance-seconds", type=float, default=2.0)
    evaluate_command.add_argument("--feedback-csv")
    evaluate_command.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate inputs and print cost estimates without running reviews.",
    )
    evaluate_command.add_argument(
        "--compare-providers",
        action="store_true",
        help="Run the same pilot clips through Gemini and the configured local endpoint.",
    )
    evaluate_command.set_defaults(handler=evaluate)

    learning_command = commands.add_parser(
        "learning",
        help="Create an offline report from consented outcome records.",
    )
    learning_command.add_argument("--minimum", type=int, default=100)
    learning_command.add_argument("--out", default="./learning_report.md")
    learning_command.set_defaults(handler=learning)

    args = parser.parse_args(argv)
    args.handler(args)


if __name__ == "__main__":
    main()
