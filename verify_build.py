"""Verify that REQ-1 is built correctly and all tests pass."""
import subprocess
import sys

def run_check(name, command):
    """Run a check and return success status."""
    print(f"\n{'='*70}")
    print(f"Checking: {name}")
    print(f"Command: {command}")
    print('='*70)
    
    try:
        result = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            text=True,
            cwd="d:\\Dev\\shadows-mail-tools"
        )
        
        if result.stdout:
            print(result.stdout)
        if result.stderr and result.returncode != 0:
            print("STDERR:", result.stderr, file=sys.stderr)
        
        success = result.returncode == 0
        status = "✅ PASS" if success else "❌ FAIL"
        print(f"\n{status}: {name}")
        return success
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return False

def main():
    """Run all verification checks."""
    checks = [
        ("Code Formatting (Black)", "python -m black --check shadows_mail_tools tests"),
        ("Import Sorting (isort)", "python -m isort --check-only shadows_mail_tools tests"),
        ("Linting (Flake8)", "python -m flake8 shadows_mail_tools tests"),
        ("Type Checking (MyPy)", "python -m mypy shadows_mail_tools --ignore-missing-imports"),
        ("Tests (Pytest)", "python -m pytest tests/ -v --tb=short"),
    ]
    
    results = []
    for name, cmd in checks:
        success = run_check(name, cmd)
        results.append((name, success))
    
    print(f"\n{'='*70}")
    print("FINAL SUMMARY")
    print('='*70)
    
    all_passed = True
    for name, success in results:
        status = "✅ PASS" if success else "❌ FAIL"
        print(f"{status}: {name}")
        if not success:
            all_passed = False
    
    print('='*70)
    
    if all_passed:
        print("\n🎉 All checks passed! REQ-1 is built and compliant.")
        return 0
    else:
        print("\n⚠️  Some checks failed. Please review the output above.")
        return 1

if __name__ == "__main__":
    sys.exit(main())
