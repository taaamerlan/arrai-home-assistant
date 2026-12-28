FROM python:3.13-alpine
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY arrai_ha ./arrai_ha
LABEL io.hass.type="app" io.hass.arch="amd64|aarch64"
VOLUME /data
CMD ["python", "-u", "-m", "arrai_ha"]
