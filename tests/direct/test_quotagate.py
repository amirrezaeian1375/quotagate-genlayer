import json

HTML_GITHUB_RATES = """
<!doctype html>
<html>
<head>
  <title>Rate limits for the REST API - GitHub Docs</title>
  <script>
    window.__FAKE_RATE__ = "999999 requests per second";
  </script>
  <style>.hidden { display: none; }</style>
</head>
<body>
  <h1>Rate limits for the REST API</h1>
  <h2>Primary rate limit for unauthenticated users</h2>
  <p>The primary rate limit for unauthenticated requests is 60 requests per hour.</p>
  <h2>Primary rate limit for authenticated users</h2>
  <p>All of these requests count towards your personal rate limit of 5,000 requests per hour.</p>
  <h2>Git LFS rate limits</h2>
  <p>Git LFS API requests have a separate rate limiting bucket with a limit of 300 requests per minute for unauthenticated requests and 3,000 requests per minute for authenticated requests.</p>
</body>
</html>
"""


def llm_json(payload: dict) -> str:
    """genlayer-test 0.30.x parses string mocks once via json.loads; double-encode
    so GenVM v0.4 receives the JSON text string just as the live host returns it."""
    return json.dumps(json.dumps(payload))


def deploy_and_register(direct_vm, direct_deploy, direct_alice):
    direct_vm.sender = direct_alice
    contract = direct_deploy("contracts/quotagate.py")
    slug = contract.register_service(
        "GitHub-REST",
        "GitHub REST API",
        "https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api",
    )
    assert slug == "github-rest"
    return contract


def mock_github_docs_and_llm(direct_vm, llm_payload: dict, html_body: str = HTML_GITHUB_RATES):
    direct_vm.mock_web(
        r".*docs\.github\.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api.*",
        {"status": 200, "body": html_body},
    )
    direct_vm.mock_llm(
        r".*Extract the published API request rate limit.*",
        llm_json(llm_payload),
    )


def test_fits_case_with_reserve_and_validator_agreement(
    direct_vm, direct_deploy, direct_alice
):
    contract = deploy_and_register(direct_vm, direct_deploy, direct_alice)
    mock_github_docs_and_llm(
        direct_vm,
        {
            "applicable": True,
            "max_requests": 60,
            "window": "HOUR",
            "quote": "The primary rate limit for unauthenticated requests is 60 requests per hour.",
        },
    )

    receipt_id = contract.check_quota(
        "github-rest", "Primary REST API", "UNAUTHENTICATED", 40, "HOUR", 10
    )
    assert receipt_id == 0
    assert contract.get_receipt_count() == 1
    assert contract.fits_quota(receipt_id) is True

    receipt = json.loads(contract.get_receipt(receipt_id))
    assert receipt["verdict"] == "FITS"
    assert receipt["published_limit"] == {
        "applicable": True,
        "max_requests": 60,
        "window": "HOUR",
    }
    assert receipt["usable_requests"] == 54
    assert receipt["headroom"] == 14
    assert receipt["deficit"] == 0
    assert direct_vm.run_validator() is True


def test_exceeds_case_with_thousand_separator_limit(
    direct_vm, direct_deploy, direct_alice
):
    contract = deploy_and_register(direct_vm, direct_deploy, direct_alice)
    mock_github_docs_and_llm(
        direct_vm,
        {
            "applicable": True,
            "max_requests": "5,000",
            "window": "PER_HOUR",
            "quote": "All of these requests count towards your personal rate limit of 5,000 requests per hour.",
        },
    )

    receipt_id = contract.check_quota(
        "github-rest", "Primary REST API", "AUTHENTICATED", 4600, "HOUR", 10
    )
    assert contract.fits_quota(receipt_id) is False

    receipt = json.loads(contract.get_receipt(receipt_id))
    assert receipt["verdict"] == "EXCEEDS"
    assert receipt["usable_requests"] == 4500
    assert receipt["headroom"] == 0
    assert receipt["deficit"] == 100
    assert direct_vm.run_validator() is True


def test_window_mismatch_refuses_unit_conversion(
    direct_vm, direct_deploy, direct_alice
):
    contract = deploy_and_register(direct_vm, direct_deploy, direct_alice)
    mock_github_docs_and_llm(
        direct_vm,
        {
            "applicable": True,
            "max_requests": 60,
            "window": "HOUR",
            "quote": "The primary rate limit for unauthenticated requests is 60 requests per hour.",
        },
    )

    receipt_id = contract.check_quota(
        "github-rest", "Primary REST API", "UNAUTHENTICATED", 1, "MINUTE", 0
    )
    assert contract.fits_quota(receipt_id) is False

    receipt = json.loads(contract.get_receipt(receipt_id))
    assert receipt["verdict"] == "WINDOW_MISMATCH"
    assert receipt["usable_requests"] == 60
    assert receipt["headroom"] == 0
    assert receipt["deficit"] == 0
    assert direct_vm.run_validator() is True


def test_validator_accepts_different_valid_quote_span_for_same_fact(
    direct_vm, direct_deploy, direct_alice
):
    contract = deploy_and_register(direct_vm, direct_deploy, direct_alice)
    mock_github_docs_and_llm(
        direct_vm,
        {
            "applicable": True,
            "max_requests": 60,
            "window": "HOUR",
            "quote": "The primary rate limit for unauthenticated requests is 60 requests per hour.",
        },
    )
    contract.check_quota(
        "github-rest", "Primary REST API", "UNAUTHENTICATED", 30, "HOUR", 0
    )

    direct_vm.clear_mocks()
    mock_github_docs_and_llm(
        direct_vm,
        {
            "applicable": True,
            "max_requests": 60,
            "window": "HOUR",
            "quote": "primary rate limit for unauthenticated requests is 60 requests per hour",
        },
    )
    assert direct_vm.run_validator() is True


def test_validator_rejects_divergent_limit_number(
    direct_vm, direct_deploy, direct_alice
):
    contract = deploy_and_register(direct_vm, direct_deploy, direct_alice)
    mock_github_docs_and_llm(
        direct_vm,
        {
            "applicable": True,
            "max_requests": 60,
            "window": "HOUR",
            "quote": "The primary rate limit for unauthenticated requests is 60 requests per hour.",
        },
    )
    contract.check_quota(
        "github-rest", "Primary REST API", "UNAUTHENTICATED", 30, "HOUR", 0
    )

    direct_vm.clear_mocks()
    mock_github_docs_and_llm(
        direct_vm,
        {
            "applicable": True,
            "max_requests": 300,
            "window": "MINUTE",
            "quote": "with a limit of 300 requests per minute for unauthenticated requests",
        },
    )
    assert direct_vm.run_validator() is False


def test_validator_rejects_forged_leader_quote(
    direct_vm, direct_deploy, direct_alice
):
    contract = deploy_and_register(direct_vm, direct_deploy, direct_alice)
    mock_github_docs_and_llm(
        direct_vm,
        {
            "applicable": True,
            "max_requests": 60,
            "window": "HOUR",
            "quote": "The primary rate limit for unauthenticated requests is 60 requests per hour.",
        },
    )
    contract.check_quota(
        "github-rest", "Primary REST API", "UNAUTHENTICATED", 30, "HOUR", 0
    )

    forged_leader = {
        "applicable": True,
        "max_requests": 60,
        "window": "HOUR",
        "quote": "Invented sentence stating 60 requests per hour that is not on the page.",
    }
    assert direct_vm.run_validator(leader_result=forged_leader) is False


def test_fabricated_quote_fails_closed_to_unclear(
    direct_vm, direct_deploy, direct_alice
):
    contract = deploy_and_register(direct_vm, direct_deploy, direct_alice)
    mock_github_docs_and_llm(
        direct_vm,
        {
            "applicable": True,
            "max_requests": 60,
            "window": "HOUR",
            "quote": "This sentence does not exist anywhere in the documentation.",
        },
    )

    receipt_id = contract.check_quota(
        "github-rest", "Primary REST API", "UNAUTHENTICATED", 30, "HOUR", 0
    )
    receipt = json.loads(contract.get_receipt(receipt_id))
    assert receipt["verdict"] == "UNCLEAR"
    assert receipt["supporting_quote"] == ""
    assert contract.fits_quota(receipt_id) is False
    assert direct_vm.run_validator() is True


def test_substring_number_mismatch_fails_closed(
    direct_vm, direct_deploy, direct_alice
):
    contract = deploy_and_register(direct_vm, direct_deploy, direct_alice)
    mock_github_docs_and_llm(
        direct_vm,
        {
            "applicable": True,
            "max_requests": 30,
            "window": "MINUTE",
            "quote": "with a limit of 300 requests per minute for unauthenticated requests",
        },
    )

    receipt_id = contract.check_quota(
        "github-rest", "Git LFS API", "UNAUTHENTICATED", 10, "MINUTE", 0
    )
    assert json.loads(contract.get_receipt(receipt_id))["verdict"] == "UNCLEAR"


def test_wrong_window_label_against_quote_fails_closed(
    direct_vm, direct_deploy, direct_alice
):
    contract = deploy_and_register(direct_vm, direct_deploy, direct_alice)
    mock_github_docs_and_llm(
        direct_vm,
        {
            "applicable": True,
            "max_requests": 60,
            "window": "MINUTE",
            "quote": "The primary rate limit for unauthenticated requests is 60 requests per hour.",
        },
    )

    receipt_id = contract.check_quota(
        "github-rest", "Primary REST API", "UNAUTHENTICATED", 10, "MINUTE", 0
    )
    assert json.loads(contract.get_receipt(receipt_id))["verdict"] == "UNCLEAR"


def test_script_content_is_stripped_and_cannot_ground_quote(
    direct_vm, direct_deploy, direct_alice
):
    contract = deploy_and_register(direct_vm, direct_deploy, direct_alice)
    mock_github_docs_and_llm(
        direct_vm,
        {
            "applicable": True,
            "max_requests": 999999,
            "window": "SECOND",
            "quote": "999999 requests per second",
        },
    )

    receipt_id = contract.check_quota(
        "github-rest", "Primary REST API", "UNAUTHENTICATED", 10, "SECOND", 0
    )
    assert json.loads(contract.get_receipt(receipt_id))["verdict"] == "UNCLEAR"


def test_empty_html_shell_returns_unclear_without_llm(
    direct_vm, direct_deploy, direct_alice
):
    contract = deploy_and_register(direct_vm, direct_deploy, direct_alice)
    direct_vm.mock_web(
        r".*docs\.github\.com.*",
        {"status": 200, "body": "<html><body><div id='root'></div></body></html>"},
    )
    direct_vm._strict_mock_mode = True

    receipt_id = contract.check_quota(
        "github-rest", "Primary REST API", "UNAUTHENTICATED", 10, "HOUR", 0
    )
    assert json.loads(contract.get_receipt(receipt_id))["verdict"] == "UNCLEAR"
    assert direct_vm.run_validator() is True


def test_ambiguous_policy_returns_unclear(direct_vm, direct_deploy, direct_alice):
    contract = deploy_and_register(direct_vm, direct_deploy, direct_alice)
    mock_github_docs_and_llm(
        direct_vm,
        {
            "applicable": False,
            "max_requests": 0,
            "window": "NONE",
            "quote": "",
        },
    )

    receipt_id = contract.check_quota(
        "github-rest", "Enterprise Custom Endpoint", "PAID", 100, "HOUR", 0
    )
    assert json.loads(contract.get_receipt(receipt_id))["verdict"] == "UNCLEAR"
    assert direct_vm.run_validator() is True


def test_long_page_excerpt_selector_surfaces_deep_section(
    direct_vm, direct_deploy, direct_alice
):
    contract = deploy_and_register(direct_vm, direct_deploy, direct_alice)
    filler = "General introduction prose without numbers. " * 600
    deep_rule = "Batch Export API allows up to 120 requests per day for free accounts."
    long_html = f"<html><body><p>{filler}</p><h2>Batch Export API</h2><p>{deep_rule}</p></body></html>"

    mock_github_docs_and_llm(
        direct_vm,
        {
            "applicable": True,
            "max_requests": 120,
            "window": "DAY",
            "quote": deep_rule,
        },
        html_body=long_html,
    )

    receipt_id = contract.check_quota(
        "github-rest", "Batch Export API", "FREE", 100, "DAY", 0
    )
    receipt = json.loads(contract.get_receipt(receipt_id))
    assert receipt["verdict"] == "FITS"
    assert receipt["headroom"] == 20


def test_http_503_reverts_as_transient_without_storing_receipt(
    direct_vm, direct_deploy, direct_alice
):
    contract = deploy_and_register(direct_vm, direct_deploy, direct_alice)
    direct_vm.mock_web(
        r".*docs\.github\.com.*",
        {"status": 503, "body": "Service Unavailable"},
    )

    with direct_vm.expect_revert("[TRANSIENT] Upstream HTTP 503"):
        contract.check_quota(
            "github-rest", "Primary REST API", "UNAUTHENTICATED", 10, "HOUR", 0
        )
    assert contract.get_receipt_count() == 0


def test_http_404_reverts_as_external_without_storing_receipt(
    direct_vm, direct_deploy, direct_alice
):
    contract = deploy_and_register(direct_vm, direct_deploy, direct_alice)
    direct_vm.mock_web(
        r".*docs\.github\.com.*",
        {"status": 404, "body": "Not Found"},
    )

    with direct_vm.expect_revert("[EXTERNAL] Upstream HTTP 404"):
        contract.check_quota(
            "github-rest", "Primary REST API", "UNAUTHENTICATED", 10, "HOUR", 0
        )
    assert contract.get_receipt_count() == 0


def test_non_json_llm_output_reverts_and_validator_forces_rotation(
    direct_vm, direct_deploy, direct_alice
):
    contract = deploy_and_register(direct_vm, direct_deploy, direct_alice)
    mock_github_docs_and_llm(
        direct_vm,
        {
            "applicable": True,
            "max_requests": 60,
            "window": "HOUR",
            "quote": "The primary rate limit for unauthenticated requests is 60 requests per hour.",
        },
    )
    contract.check_quota(
        "github-rest", "Primary REST API", "UNAUTHENTICATED", 10, "HOUR", 0
    )
    # Simulate a leader that failed with [LLM_ERROR]: validator must disagree (False) to rotate
    from genlayer import vm as gl_vm
    assert direct_vm.run_validator(
        leader_error=gl_vm.UserError("[LLM_ERROR] Model did not return a JSON object")
    ) is False


def test_service_registry_is_immutable_and_multi_tenant(
    direct_vm, direct_deploy, direct_alice, direct_bob
):
    contract = deploy_and_register(direct_vm, direct_deploy, direct_alice)
    assert contract.get_service_count() == 1

    service_info = json.loads(contract.get_service("GITHUB-REST"))
    assert service_info["provider"] == "GitHub REST API"

    direct_vm.sender = direct_bob
    with direct_vm.expect_revert("already registered"):
        contract.register_service(
            "github-rest", "Spoofed Provider", "https://spoof.example.com/docs"
        )

    slug2 = contract.register_service(
        "open-meteo", "Open-Meteo API", "https://open-meteo.com/en/docs"
    )
    assert slug2 == "open-meteo"
    assert contract.get_service_count() == 2


def test_url_hygiene_rejects_unsafe_urls(direct_vm, direct_deploy, direct_alice):
    direct_vm.sender = direct_alice
    contract = direct_deploy("contracts/quotagate.py")

    bad_urls = [
        "http://docs.github.com/rate-limits",
        "https://localhost/rate-limits",
        "https://127.0.0.1/rate-limits",
        "https://docs.github.com:8443/rate-limits",
        "https://token@docs.github.com/rate-limits",
        "https://docs.github.com/rate-limits#anchor",
        "https://internal.service.local/rate-limits",
    ]
    for idx, url in enumerate(bad_urls):
        with direct_vm.expect_revert("valid public HTTPS URL"):
            contract.register_service(f"svc-{idx}", "Test API", url)


def test_input_validation_reverts_before_nondet_calls(
    direct_vm, direct_deploy, direct_alice
):
    contract = deploy_and_register(direct_vm, direct_deploy, direct_alice)
    direct_vm._strict_mock_mode = True

    with direct_vm.expect_revert("Unknown service_id"):
        contract.check_quota("missing-svc", "REST API", "FREE", 10, "HOUR", 0)

    with direct_vm.expect_revert("Unsupported auth_tier"):
        contract.check_quota("github-rest", "REST API", "VIP_CUSTOM", 10, "HOUR", 0)

    with direct_vm.expect_revert("Unsupported window_unit"):
        contract.check_quota("github-rest", "REST API", "FREE", 10, "MONTH", 0)

    with direct_vm.expect_revert("planned_requests"):
        contract.check_quota("github-rest", "REST API", "FREE", 0, "HOUR", 0)

    with direct_vm.expect_revert("reserve_pct"):
        contract.check_quota("github-rest", "REST API", "FREE", 10, "HOUR", 95)


def test_rules_and_missing_receipt_views(direct_vm, direct_deploy, direct_alice):
    direct_vm.sender = direct_alice
    contract = direct_deploy("contracts/quotagate.py")

    rules = json.loads(contract.rules())
    assert rules["verdicts"] == ["FITS", "EXCEEDS", "WINDOW_MISMATCH", "UNCLEAR"]
    assert contract.get_receipt(99) == ""
    assert contract.fits_quota(99) is False
