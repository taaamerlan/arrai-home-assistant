FROM python:3.13-alpine
WORKDIR /app
COPY arrai/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY custom_components/arrai/arrai_ha ./arrai_ha
COPY arrai/app.py arrai/ha_http.py arrai/page.py ./
COPY arrai/www ./www
LABEL io.hass.type="app" io.hass.arch="amd64|aarch64"
VOLUME /data
CMD ["python", "-u", "app.py"]
