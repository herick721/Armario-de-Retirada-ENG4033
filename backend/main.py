"""Ponto de entrada: sobe o servidor.

    python -m backend.main --fake                  # sem Arduino: o terminal simula o hardware
    python -m backend.main                         # com o Arduino na porta SERIAL_PORT
    python -m backend.main --fake --host 0.0.0.0   # abre na rede (celular na mesma Wi-Fi)
"""
import argparse

import uvicorn

from backend.api import criar_app


def main():
    parser = argparse.ArgumentParser(description="Backend do armário de retirada")
    parser.add_argument("--fake", action="store_true", help="simula o Arduino pelo terminal e libera as rotas de demo")
    parser.add_argument("--host", default="127.0.0.1",
                        help="127.0.0.1 (padrão) só este PC acessa; 0.0.0.0 abre na rede local")
    parser.add_argument("--porta-http", "--porta", dest="porta_http", type=int, default=8000,
                        help="porta HTTP (padrão 8000)")
    args = parser.parse_args()

    app = criar_app(fake=args.fake)
    uvicorn.run(app, host=args.host, port=args.porta_http)


if __name__ == "__main__":
    main()
