"""Manual test script for config loader."""
import tempfile
import yaml
from pathlib import Path

from shadows_mail_tools.config_loader import ConfigLoader, ConfigLoadError, ConfigValidationError

# Test 1: Valid config
print("Test 1: Loading valid configuration...")
config_data = {
    "settings": {"concurrency": 5, "checkpoint_interval": 200},
    "accounts": [
        {
            "name": "test_account",
            "source_host": "imap.source.com",
            "source_username": "user@source.com",
            "source_password": "pass123",
            "dest_host": "imap.dest.com",
            "dest_username": "user@dest.com",
            "dest_password": "pass456",
        }
    ],
}

with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
    yaml.dump(config_data, f)
    temp_path = f.name

try:
    loader = ConfigLoader(temp_path)
    config = loader.load()
    print(f"✓ SUCCESS: Loaded config with {len(config.accounts)} account(s)")
    print(f"  Concurrency: {config.settings.concurrency}")
    print(f"  Checkpoint interval: {config.settings.checkpoint_interval}")
except Exception as e:
    print(f"✗ FAILED: {e}")

Path(temp_path).unlink()

# Test 2: CLI overrides
print("\nTest 2: CLI overrides...")
config_data = {
    "settings": {"concurrency": 3, "checkpoint_interval": 100},
    "accounts": [
        {
            "name": "test_account",
            "source_host": "imap.source.com",
            "source_username": "user@source.com",
            "source_password": "pass123",
            "dest_host": "imap.dest.com",
            "dest_username": "user@dest.com",
            "dest_password": "pass456",
        }
    ],
}

with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
    yaml.dump(config_data, f)
    temp_path = f.name

try:
    loader = ConfigLoader(temp_path)
    config = loader.load(concurrency=10, checkpoint_interval=500)
    assert config.settings.concurrency == 10
    assert config.settings.checkpoint_interval == 500
    print("✓ SUCCESS: CLI overrides work correctly")
except Exception as e:
    print(f"✗ FAILED: {e}")

Path(temp_path).unlink()

# Test 3: Missing required field
print("\nTest 3: Missing required field...")
config_data = {
    "accounts": [
        {
            "name": "test_account",
            "source_host": "imap.source.com",
            # Missing required fields
        }
    ],
}

with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
    yaml.dump(config_data, f)
    temp_path = f.name

try:
    loader = ConfigLoader(temp_path)
    loader.load()
    print("✗ FAILED: Should have raised ConfigValidationError")
except ConfigValidationError as e:
    print(f"✓ SUCCESS: Correctly raised ConfigValidationError: {e}")
except Exception as e:
    print(f"✗ FAILED: Wrong exception type: {e}")

Path(temp_path).unlink()

# Test 4: No accounts
print("\nTest 4: No accounts...")
config_data = {"accounts": []}

with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
    yaml.dump(config_data, f)
    temp_path = f.name

try:
    loader = ConfigLoader(temp_path)
    loader.load()
    print("✗ FAILED: Should have raised ConfigValidationError")
except ConfigValidationError as e:
    print(f"✓ SUCCESS: Correctly raised ConfigValidationError: {e}")
except Exception as e:
    print(f"✗ FAILED: Wrong exception type: {e}")

Path(temp_path).unlink()

print("\nAll manual tests completed!")
