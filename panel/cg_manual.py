"""Shared certificate selection for the installer, CLI and authenticated HTTPS panel."""
import argparse
import base64
import binascii
import concurrent.futures
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import ssl
import stat
import subprocess
import sys
import tempfile
import time

LIMIT = 1024 * 1024


def read_file(name, root=None):
    p = Path(name)
    if not p.is_absolute() or '..' in p.parts:
        raise ValueError('请填写证书链和私钥的绝对路径')
    p = p.resolve(strict=True)
    blocked = [Path('/proc'), Path('/sys'), Path('/dev'), Path('/tmp').resolve(), Path('/var/tmp').resolve()]
    if root:
        blocked.append(Path(root).resolve())
    if any(d == p or d in p.parents for d in blocked):
        raise ValueError('请选择 ClashGate 目录及临时目录以外的证书和私钥')
    with os.fdopen(os.open(p, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), 'rb') as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise ValueError('请选择普通文件')
        data = f.read(LIMIT + 1)
    if not data or len(data) > LIMIT:
        raise ValueError('证书或私钥为空或过大')
    return data


def _resolve_dir(dir_name, root=None):
    """Find a certificate chain and private key inside a single server directory."""
    d = Path((dir_name or '').strip())
    if not d.is_absolute() or '..' in d.parts:
        raise ValueError('请填写证书链和私钥的绝对路径')
    try:
        d = d.resolve(strict=True)
    except OSError:
        raise ValueError('证书或私钥无法读取、格式错误或不匹配') from None
    blocked = [Path('/proc'), Path('/sys'), Path('/dev'), Path('/tmp').resolve(), Path('/var/tmp').resolve()]
    if root:
        blocked.append(Path(root).resolve())
    if any(b == d or b in d.parents for b in blocked):
        raise ValueError('请选择 ClashGate 目录及临时目录以外的证书和私钥')
    if not d.is_dir():
        raise ValueError('请填写证书链和私钥的绝对路径')
    cert_names = ('fullchain.pem', 'fullchain.cer', 'fullchain.crt', 'cert.pem', 'certificate.pem', 'server.crt')
    key_names = ('privkey.pem', 'privkey.key', 'key.pem', 'private.key', 'server.key')
    cert_path = next((d / n for n in cert_names if (d / n).is_file()), None)
    key_path = next((d / n for n in key_names if (d / n).is_file()), None)
    if cert_path is None or key_path is None:
        for f in sorted(d.iterdir()):
            if not f.is_file() or f.suffix.lower() not in ('.pem', '.crt', '.cer', '.key'):
                continue
            try:
                with f.open('rb') as fp:
                    head = fp.read(4096)
            except OSError:
                continue
            if cert_path is None and b'-----BEGIN CERTIFICATE-----' in head and 'key' not in f.name.lower():
                cert_path = f
            if key_path is None and b'PRIVATE KEY-----' in head:
                key_path = f
    if cert_path is None or key_path is None:
        raise ValueError('证书或私钥无法读取、格式错误或不匹配')
    return str(cert_path), str(key_path)


def source(root):
    try:
        data = json.loads((Path(root) / 'certs/source.json').read_text())
        return {k: str(data[k]) for k in ('cert', 'key')}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def atomic(path, data, group=None):
    path = Path(path)
    with tempfile.NamedTemporaryFile(dir=str(path.parent), delete=False) as tmp:
        try:
            tmp.write(data)
            tmp.flush()
            if group is not None:
                os.fchown(tmp.fileno(), 0, group)
                os.fchmod(tmp.fileno(), 0o640)
            os.replace(tmp.name, path)
        finally:
            if os.path.exists(tmp.name):
                os.unlink(tmp.name)


def ip(value):
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return ''


def domain(value):
    return len(value) <= 253 and re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:[a-z]{2,63}|xn--[a-z0-9-]{2,59})', value)


def local_ips(server):
    ips = {ip(server)}
    try:
        out = subprocess.check_output(['ip', '-o', 'addr', 'show', 'scope', 'global'], timeout=3, stderr=subprocess.DEVNULL)
        ips.update(ip(x) for x in re.findall(r'inet6? (\S+?)/', out.decode()))
    except (OSError, subprocess.SubprocessError):
        pass
    return ips - {''}


def resolves(host, local):
    if ip(host):
        return host in local
    try:
        out = subprocess.check_output(['getent', 'ahosts', host], timeout=3, stderr=subprocess.DEVNULL)
        return any(ip(line.split()[0]) in local for line in out.decode().splitlines() if line.strip())
    except (OSError, subprocess.SubprocessError):
        return False


class Pair:
    def __init__(self, root, src, chain, key, current, server):
        self.src = src
        try:
            if src:
                chain, key = read_file(src['cert'], root), read_file(src['key'], root)
            if not chain or not key or max(len(chain), len(key)) > LIMIT:
                raise ValueError('请选择完整证书链与私钥')
            blocks = re.findall(rb'-----BEGIN CERTIFICATE-----\s+([a-zA-Z0-9+/=\s]+?)-----END CERTIFICATE-----', chain)
            if not blocks:
                raise ValueError('无法识别 PEM 证书')
            self.chain = b''.join(ssl.DER_cert_to_PEM_cert(base64.b64decode(b''.join(b.split()), validate=True)).encode() for b in blocks)
            match = re.search(rb'-----BEGIN ((?:EC |RSA |DSA )?PRIVATE KEY)-----\s+[a-zA-Z0-9+/=\s]+?-----END \1-----', key)
            if not match:
                raise ValueError('请使用未加密的 PEM 私钥')
            self.key = match.group() + b'\n'
            with tempfile.TemporaryDirectory() as tmp:
                crt, secret = Path(tmp) / 'fullchain.pem', Path(tmp) / 'privkey.pem'
                crt.write_bytes(self.chain)
                secret.write_bytes(self.key)
                ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(str(crt), str(secret), password='')
                info = ssl._ssl._test_decode_cert(str(crt))
        except (OSError, RuntimeError, KeyError, binascii.Error):
            raise ValueError('证书或私钥无法读取、格式错误或不匹配') from None
        if not ssl.cert_time_to_seconds(info['notBefore']) <= time.time() < ssl.cert_time_to_seconds(info['notAfter']):
            raise ValueError('证书已过期或尚未生效')
        self.fingerprint = hashlib.sha256(self.chain).hexdigest()
        self.hosts, self.wild = [], []
        self.local = local_ips(server)
        for kind, name in info.get('subjectAltName', ()):
            name = name.lower()
            if kind == 'DNS' and name.startswith('*.') and domain(name[2:]):
                self.wild.append(name)
            elif kind == 'DNS' and domain(name):
                self.hosts.append(name)
            elif kind == 'IP Address' and ip(name) and ip(name) in (self.local | {ip(current)}):
                self.hosts.append(ip(name))
        self.hosts = list(dict.fromkeys(self.hosts))
        raw_cur = (current or '').strip().lower().removeprefix('*.').strip('[]')
        self.current = ip(raw_cur) or raw_cur
        if self.covers(self.current) and self.current not in self.hosts:
            self.hosts.insert(0, self.current)
        if not self.hosts and not self.wild:
            raise ValueError('证书中未找到可用域名或本机 IP')

    def covers(self, host):
        norm = (host or '').strip().lower().strip('[]')
        if ip(norm):
            return ip(norm) in self.hosts
        return bool(domain(norm) and (norm in self.hosts or '*.' + norm.partition('.')[2] in self.wild))

    def choices(self):
        host = ''
        if self.covers(self.current):
            host = self.current
        elif len(self.hosts) == 1 and not self.wild:
            host = self.hosts[0]
        elif 0 < len(self.hosts) <= 8:
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                hits = [h for h, yes in zip(self.hosts, pool.map(lambda h: resolves(h, self.local), self.hosts)) if yes]
            if len(hits) == 1:
                host = hits[0]
        return dict(host=host, hosts=self.hosts, wild=self.wild, fingerprint=self.fingerprint)

    def stage(self, dest):
        dest = Path(dest)
        atomic(dest / 'fullchain.pem', self.chain)
        atomic(dest / 'privkey.pem', self.key)
        if self.src:
            atomic(dest / 'source.json', json.dumps(self.src).encode())
        elif (dest / 'source.json').exists():
            (dest / 'source.json').unlink()


def main():
    parser = argparse.ArgumentParser()
    for name in ('root', 'dest', 'current', 'server', 'host', 'cert', 'key'):
        parser.add_argument('--' + name, default='')
    parser.add_argument('--interactive', action='store_true')
    args = parser.parse_args()
    src = dict(cert=args.cert, key=args.key) if args.cert or args.key else {}
    folder = Path(args.dest)
    try:
        chain_data = None if src else read_file(folder / 'fullchain.pem')
        key_data = None if src else read_file(folder / 'privkey.pem')
    except OSError:
        raise ValueError('证书或私钥无法读取、格式错误或不匹配') from None
    pair = Pair(args.root, src, chain_data, key_data, args.current, args.server)
    host = args.host.lower() or pair.choices()['host']
    if not host and args.interactive:
        print(*['%d. %s' % (i, h) for i, h in enumerate(pair.hosts, 1)], *pair.wild, sep='\n', file=sys.stderr)
        while True:
            print('请选择编号或输入证书覆盖的具体域名（q 取消）：', end='', file=sys.stderr, flush=True)
            host = input().strip().lower()
            if host == 'q':
                sys.exit(2)
            if host.isdecimal() and 1 <= int(host) <= len(pair.hosts):
                host = pair.hosts[int(host)-1]
            if pair.covers(host):
                break
    if not pair.covers(host):
        raise ValueError('请指定证书覆盖的具体域名或本机 IP')
    pair.stage(folder)
    print(host)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, EOFError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)


def sync_error(root):
    try:
        return (Path(root)/'certs/sync-error').read_text()[:300]
    except OSError:
        return ''
