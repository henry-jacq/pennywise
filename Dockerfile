FROM python:3.14-slim

# "Today" decides what is due, so the clock must be local. Override with -e TZ=...
ENV TZ=Asia/Kolkata

# The base image leaves these out. Compiling them starts each command about 40% faster.
RUN python -m compileall -q -x '/(test|site-packages)/' /usr/local/lib/python3.14 \
    && useradd --uid 1000 --no-create-home pennywise

WORKDIR /app

# Installed before the code is copied, so a code change does not reinstall them.
COPY requirements.txt .
RUN pip install --no-cache-dir --root-user-action=ignore -r requirements.txt

COPY alembic.ini main.py ./
COPY migrations ./migrations
COPY app ./app

# The user below cannot write to /app, so Python could not save this later.
RUN python -m compileall -q main.py app
USER pennywise

# Mount the folder with your seed and plan files here.
WORKDIR /data
ENTRYPOINT ["python", "/app/main.py"]
CMD ["--help"]
