"""Side investigation: labeling developer sentiment with a teacher model and a distilled student.

    python -m experiments.sentiment teacher sample -n 5000
    python -m experiments.sentiment reference --labeler strong --tier strong
    python -m experiments.sentiment train [--finetuned]
    python -m experiments.sentiment.labeling      # experiments S1 to S7
    python -m experiments.sentiment.finetune      # experiment S8
"""
import argparse
import json

from experiments.sentiment import labels


def main():
    parser = argparse.ArgumentParser(prog='experiments.sentiment')
    sub = parser.add_subparsers(dest='command', required=True)
    teacher = sub.add_parser('teacher', help='label posts with the large model')
    teacher.add_argument('reason', choices=['sample', 'uncertain', 'switch'])
    teacher.add_argument('-n', type=int, default=1000)
    ref = sub.add_parser('reference', help='re-label a teacher split with another labeler')
    ref.add_argument('--labeler', default='strong')
    ref.add_argument('--tier', default='strong', choices=['fast', 'mid', 'reason', 'strong'])
    ref.add_argument('--split', default='test', choices=['train', 'test'])
    tr = sub.add_parser('train', help='train and evaluate the student')
    tr.add_argument('--finetuned', action='store_true')
    tr.add_argument('--base', default='sentence-transformers/all-MiniLM-L6-v2')
    sub.add_parser('label', help='apply the current student to unlabeled posts')
    args = parser.parse_args()
    if args.command == 'teacher':
        print('labeled', labels.run_teacher(args.n, args.reason))
    elif args.command == 'reference':
        print('labeled', labels.run_reference(args.labeler, args.tier, args.split))
    elif args.command == 'train':
        result = labels.train_finetuned(args.base) if args.finetuned else labels.train()
        print(json.dumps(result[1], indent=2, default=str))
    else:
        print('labeled', labels.apply())


if __name__ == '__main__':
    main()
