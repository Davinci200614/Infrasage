#!/usr/bin/env python3
"""Validate a catalogue directory with the runtime schema and research policy."""
import argparse
from pathlib import Path
import sys

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.diagnosis.catalogue_loader import CatalogueError, DEFAULT_CATALOGUE_DIR, load_catalogues


def validate(base=DEFAULT_CATALOGUE_DIR, *, probabilities_path=None):
    catalogue = load_catalogues(base, research_mode=True, probabilities_path=probabilities_path)
    knowledge = catalogue.metadata['knowledge']
    tests = catalogue.metadata['tests']
    model = catalogue.metadata['model']
    count = sum(len(test.likelihoods) for test in catalogue.tests.values())
    print(f'PASS: {len(catalogue.hypotheses)} hypotheses, {len(catalogue.tests)} tests, '
          f'{len(knowledge["relationships"])} relationship groups, {count} complete likelihood distributions')
    print(f'Model status: {model["status"]}. Validation does not enable live execution.')
    return knowledge, tests, model


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', nargs='?', type=Path, default=DEFAULT_CATALOGUE_DIR)
    parser.add_argument('--probabilities', type=Path, help='Validate an alternate model against the selected directory')
    args = parser.parse_args(argv)
    try:
        validate(args.directory, probabilities_path=args.probabilities)
    except (CatalogueError, PermissionError) as error:
        print(f'ERROR: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
