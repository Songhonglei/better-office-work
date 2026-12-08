import argparse

import uvicorn

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='OpenMontage local workbench')
    parser.add_argument('--port', type=int, default=4750)
    args = parser.parse_args()
    uvicorn.run('studio_bridge.server:app', host='127.0.0.1', port=args.port, log_level='warning')
