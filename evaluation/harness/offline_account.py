"""Run from the trusted verifier checkout with the submission commit available locally."""
import argparse
import json

from windowed_auth import authenticated_accounting
from windowed_verify import trusted_accounting


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--head', required=True)
    parser.add_argument('--ledger', required=True)
    parser.add_argument('--tape', required=True)
    parser.add_argument('--trusted-sha256', nargs='?',
                        help='Independent verifier pin for the full canonical ledger; never from the submission')
    parser.add_argument('--attestation',
                        help='Sealed forshor.verifier-attestation/v1 JSON emitted outside the submission tree')
    parser.add_argument('--verifier-key-file',
                        help='Verifier-held HMAC key file outside the submission tree (never self-declared)')
    parser.add_argument('--forshor',
                        help='Optional pinned ForShor checkout for independent schedule total cross-check')
    args = parser.parse_args()
    if args.attestation is not None or args.verifier_key_file is not None:
        code, result = authenticated_accounting(
            args.head,
            args.ledger,
            args.tape,
            attestation_path=args.attestation,
            verifier_key_path=args.verifier_key_file,
            forshor_path=args.forshor,
        )
        print(json.dumps(result))
        raise SystemExit(code)
    result = trusted_accounting(args.head, args.ledger, args.tape, trusted_sha256=args.trusted_sha256)
    print(json.dumps(result))
    raise SystemExit(0 if result['status'] == 'accounted-only' else 1)
