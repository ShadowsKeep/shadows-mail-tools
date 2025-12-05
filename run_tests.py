"""Run tests and display results."""
import subprocess
import sys

def run_tests():
    """Run pytest and display results."""
    print("=" * 70)
    print("Running Test Suite for REQ-1")
    print("=" * 70)
    print()
    
    # Run pytest with verbose output
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/", "-v", "--tb=short", "--color=yes"],
        capture_output=True,
        text=True,
        cwd="d:\\Dev\\shadows-mail-tools"
    )
    
    # Print output
    if result.stdout:
        print(result.stdout)
    
    if result.stderr:
        print("STDERR:", result.stderr, file=sys.stderr)
    
    print()
    print("=" * 70)
    print(f"Test Exit Code: {result.returncode}")
    print("=" * 70)
    
    if result.returncode == 0:
        print("✅ All tests passed!")
    else:
        print("❌ Some tests failed")
    
    return result.returncode

if __name__ == "__main__":
    sys.exit(run_tests())
