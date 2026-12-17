FROM ubuntu:24.04

RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends fortune-mod fortunes cowsay netcat-openbsd && rm -rf /var/lib/apt/lists/*

ENV PATH="/usr/games:${PATH}"

RUN groupadd -g 10001 wisecow && \
    useradd -u 10001 -g wisecow -m -s /bin/bash wisecow && \
    mkdir -p /app

WORKDIR /app

COPY wisecow.sh /app/wisecow.sh
RUN chmod 0755 /app/wisecow.sh

USER wisecow

EXPOSE 4499

CMD ["./wisecow.sh"]
