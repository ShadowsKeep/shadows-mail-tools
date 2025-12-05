"""Setup configuration for shadows-mail-tools."""
from setuptools import find_packages, setup

setup(
    name="shadows-mail-tools",
    version="0.1.0",
    description="Terminal dashboard for email migration",
    author="NICKLOUBSER",
    packages=find_packages(),
    install_requires=[
        "rich>=13.7.0",
        "textual>=0.45.0",
        "click>=8.1.7",
        "imaplib2>=3.6",
        "email-validator>=2.1.0",
    ],
    python_requires=">=3.9",
    entry_points={
        "console_scripts": [
            "shadows-mail=shadows_mail_tools.cli:main",
        ],
    },
)

