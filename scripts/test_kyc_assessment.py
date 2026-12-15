import traceback

from django.contrib.auth import get_user_model

from kyc.services import RiskAssessmentService

User = get_user_model()


def run_test():
    print("\n>>> STARTING KYC TEST ASSESSMENT")
    # Get a user (create one/get first)
    user = User.objects.first()
    if not user:
        print("No users found. Creating test user...")
        user = User.objects.create_user("testuser", "test@example.com", "password123")
        user.save()

    print(f"--- Assessment for User: {user.username} ---")

    # Run assessment
    try:
        # Trigger new assessment
        print("Running RiskAssessmentService.assess_user()...")
        risk_score = RiskAssessmentService.assess_user(user, triggered_by="test_script")

        print("\n--- RESULTS ---")
        print(f"Risk Level:            {risk_score.get_risk_level_display()}")
        print(f"Total Score:           {risk_score.total_score}/100")
        print(f"Status:                {risk_score.get_assessment_status_display()}")
        print(f"Requires Manual Review:{risk_score.requires_manual_review}")

        print("\n--- RECOMMENDATIONS ---")
        if risk_score.recommendations:
            for rec in risk_score.recommendations:
                print(f"[!] {rec}")
        else:
            print("[OK] No recommendations (Profile is good)")

        print("\n--- SCORE BREAKDOWN ---")
        print(f"Documents:   {risk_score.document_score}")
        print(f"Profile:     {risk_score.profile_score}")
        print(f"Financial:   {risk_score.financial_score}")
        print(f"Consistency: {risk_score.consistency_score}")

    except Exception as e:
        print(f"!!! Error during assessment: {str(e)}")
        traceback.print_exc()

    print("\n-------------------------------------------")


# Run immediately
run_test()
