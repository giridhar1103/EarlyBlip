import argparse
import json


def main():
    parser = argparse.ArgumentParser(prog='earlyblip', description='EarlyBlip commands')
    sub = parser.add_subparsers(dest='command', required=True)
    ingest = sub.add_parser('ingest', help='run the ingest worker (backfill and live)')
    ingest.add_argument('--hn-lanes', type=int, default=2)
    ingest.add_argument('--gdelt-lanes', type=int, default=4)
    sub.add_parser('counter', help='run the counting worker (term counts and trends)')
    sub.add_parser('operator', help='run the model worker (classification and notes)')
    terms = sub.add_parser('terms', help='one-off term jobs')
    terms.add_argument('action', choices=['vocab', 'backfill', 'refresh', 'canon', 'pairs', 'trends', 'briefs'])
    terms.add_argument('--days', type=int, default=183)
    sub.add_parser('plan', help='create any missing partitions')
    sub.add_parser('sweep', help='delete raw files whose partitions are committed')
    sub.add_parser('status', help='print pipeline status as JSON')
    requeue = sub.add_parser('requeue-dead', help='give dead partitions a fresh set of attempts')
    requeue.add_argument('--source', choices=['hn', 'gdelt'])
    reprocess = sub.add_parser('reprocess', help='queue every loaded window of a source for another pass')
    reprocess.add_argument('source', choices=['hn', 'gdelt'])
    args = parser.parse_args()

    if args.command == 'ingest':
        from .ingest import run
        run(args.hn_lanes, args.gdelt_lanes)
    elif args.command == 'counter':
        from .worker import counter_loop
        counter_loop()
    elif args.command == 'operator':
        from .worker import operator_loop
        operator_loop()
    elif args.command == 'terms':
        from . import terms as t
        if args.action == 'vocab':
            t.build_vocabulary()
        elif args.action == 'backfill':
            t.backfill(args.days)
        elif args.action == 'refresh':
            t.refresh_recent(args.days, log=print)
        elif args.action == 'canon':
            from . import canon
            print(canon.run())
        elif args.action == 'pairs':
            from . import canon
            canon.compute_pairs()
        elif args.action == 'trends':
            from . import trends
            print(trends.refresh())
        else:
            from . import techbrief
            print('briefs', techbrief.refresh())
    elif args.command in ('plan', 'requeue-dead', 'reprocess'):
        from . import ledger
        from .db import connect
        with connect() as conn:
            if args.command == 'plan':
                print(ledger.plan(conn))
            elif args.command == 'requeue-dead':
                print('requeued', ledger.requeue_dead(conn, args.source))
            else:
                print('queued', ledger.reprocess(conn, args.source))
    elif args.command == 'sweep':
        from .ingest import sweep
        print('deleted', sweep(), 'raw files')
    elif args.command == 'status':
        from .status import pipeline_status
        print(json.dumps(pipeline_status(), indent=2, default=str))


if __name__ == '__main__':
    main()
