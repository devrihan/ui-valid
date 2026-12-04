"""Typed failures. Each maps to a distinct process exit code (see cli.py)."""


class ValidatorError(Exception):
    exit_code = 1


class ConfigError(ValidatorError):
    exit_code = 6


class LoginError(ValidatorError):
    exit_code = 2


class NavigationError(ValidatorError):
    exit_code = 3


class ExtractionError(ValidatorError):
    exit_code = 4


class DatabaseNotConfigured(ValidatorError):
    exit_code = 5
