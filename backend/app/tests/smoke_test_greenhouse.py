"""
Live integration smoke test for GreenhouseSource.
Attempts to query public demonstration boards on Greenhouse.
Distinguishes real live retrieval from offline mocked execution.
"""
import sys
import httpx
from sources.greenhouse_source import GreenhouseSource


def run_smoke_test():
    print("=== GREENHOUSE LIVE INTEGRATION SMOKE TEST ===")
    board_tokens = ["cloudflare", "github"]
    print(f"Targeting public boards: {board_tokens}")

    try:
        source = GreenhouseSource(
            board_tokens=board_tokens,
            filter_internships_only=False,  # Grab first few published roles to verify network API contract
            fail_silently=False,
            timeout=10.0,
        )
        print("Connecting to https://boards-api.greenhouse.io...")
        listings = source.get_internships(page=1, page_size=5)

        if listings:
            print(f"SUCCESS: Successfully retrieved {len(listings)} live listings from Greenhouse API!")
            for idx, item in enumerate(listings, 1):
                print(f"\n[{idx}] {item.internship_title}")
                print(f"    Company: {item.company_name} (Source: {item.source_name})")
                print(f"    ID: {item.internship_id}")
                print(f"    Location: {item.location} (Mode: {item.work_mode})")
                print(f"    URL: {item.original_listing_url}")
                print(f"    Trust Status: {item.verification_status}")
            return True
        else:
            print("Response received, but 0 listings returned for boards.")
            return False

    except httpx.ConnectError as conn_err:
        print(f"NETWORK BLOCKED / OFFLINE: Unable to reach external host ({conn_err}).")
        print("Note: This is expected when running inside an isolated local sandbox without outbound network access.")
        return False
    except Exception as exc:
        print(f"SMOKE TEST FAILED with exception: {type(exc).__name__}: {exc}")
        return False


if __name__ == "__main__":
    success = run_smoke_test()
    sys.exit(0 if success else 1)

