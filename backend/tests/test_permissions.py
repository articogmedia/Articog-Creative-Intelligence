import unittest

from app.core.permissions import Permission, ROLE_PERMISSIONS, has_permission
from app.schemas.reviews import UserRole


class RolePermissionMatrixTests(unittest.TestCase):
    EXPECTED = {
        UserRole.ADMIN: set(Permission),
        UserRole.PRODUCER: {
            Permission.WORKSPACE_READ,
            Permission.PROJECT_CREATE,
            Permission.PROJECT_CONTEXT_EDIT,
            Permission.PROJECT_OBJECTIVE_EDIT,
            Permission.PROJECT_BRIEF_EDIT,
            Permission.ASSET_UPLOAD,
            Permission.ASSET_VALIDATE,
            Permission.ASSET_READ,
            Permission.REVIEW_START,
            Permission.REVIEW_READ,
            Permission.REVIEW_CONTROL,
            Permission.FILM_CONSENT_RECORD,
            Permission.FILM_SCENE_MANAGE,
            Permission.RUBRIC_READ,
            Permission.RIGHTS_READ,
            Permission.RIGHTS_CLEAR,
            Permission.DELIVERY_READ,
            Permission.CLIENT_REPORT_MANAGE,
        },
        UserRole.CREATIVE_DIRECTOR: {
            Permission.WORKSPACE_READ,
            Permission.ASSET_READ,
            Permission.REVIEW_READ,
            Permission.REVIEW_START,
            Permission.REVIEW_CONTROL,
            Permission.AI_REGENERATION_MANAGE,
            Permission.FILM_SCENE_MANAGE,
            Permission.FILM_SCENE_ADJUDICATE,
            Permission.RUBRIC_READ,
            Permission.RUBRIC_MANAGE,
            Permission.FINDING_RESOLVE,
            Permission.ARTISTIC_APPROVE,
            Permission.RIGHTS_READ,
            Permission.DELIVERY_READ,
            Permission.CLIENT_REPORT_MANAGE,
        },
        UserRole.EDITOR: {
            Permission.WORKSPACE_READ,
            Permission.ASSET_UPLOAD,
            Permission.ASSET_VALIDATE,
            Permission.ASSET_READ,
            Permission.REVIEW_START,
            Permission.REVIEW_READ,
            Permission.REVIEW_CONTROL,
            Permission.RUBRIC_READ,
            Permission.RIGHTS_READ,
            Permission.FINDING_RESOLVE,
            Permission.FILM_SCENE_MANAGE,
        },
        UserRole.MARKETER: {
            Permission.WORKSPACE_READ,
            Permission.PROJECT_CONTEXT_EDIT,
            Permission.PROJECT_OBJECTIVE_EDIT,
            Permission.ASSET_READ,
            Permission.REVIEW_READ,
            Permission.RUBRIC_READ,
            Permission.RIGHTS_READ,
            Permission.OUTCOME_READ,
            Permission.OUTCOME_WRITE,
        },
        UserRole.QC_LEAD: {
            Permission.WORKSPACE_READ,
            Permission.ASSET_VALIDATE,
            Permission.ASSET_READ,
            Permission.REVIEW_READ,
            Permission.RUBRIC_READ,
            Permission.RIGHTS_READ,
            Permission.DELIVERY_READ,
            Permission.DELIVERY_VERIFY,
            Permission.DELIVERY_PROFILE_MANAGE,
        },
        UserRole.LEGAL_REVIEWER: {
            Permission.WORKSPACE_READ,
            Permission.ASSET_READ,
            Permission.REVIEW_READ,
            Permission.RUBRIC_READ,
            Permission.RIGHTS_READ,
            Permission.RIGHTS_CLEAR,
            Permission.FINDING_RESOLVE,
        },
        UserRole.CLIENT: {Permission.CLIENT_REPORT_READ},
    }

    def test_each_role_has_only_its_declared_permissions(self) -> None:
        self.assertEqual(set(ROLE_PERMISSIONS), set(UserRole))
        for role, expected in self.EXPECTED.items():
            for permission in Permission:
                with self.subTest(role=role.value, permission=permission.value):
                    self.assertEqual(
                        has_permission(role, permission),
                        permission in expected,
                    )

    def test_legacy_reviewer_alias_matches_creative_director(self) -> None:
        for permission in Permission:
            self.assertEqual(
                has_permission("reviewer", permission),
                has_permission(UserRole.CREATIVE_DIRECTOR, permission),
            )
