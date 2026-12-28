# The elastic Hive image: one AgentCore Runtime microVM per Swarm Out run (design
# docs/design/2026-11-20-swarm-out-multi-carrier.md §6.3). The Hive release package installed
# the way a Hive's first boot installs it (backend/hive/user_data.py steps 1-4), without
# Caddy: AgentCore's session endpoint is the outer auth layer, hive_auth the inner one.
#
# No `# syntax=` line: BuildKit's built-in Dockerfile frontend (Docker 23+, finch) has the
# RUN --mount used below, and that line would make every build pull the frontend image from
# Docker Hub, which refuses anonymous pulls past its rate limit (CodeBuild's shared addresses,
# backend/hive/elastic_image_build, reach it often).
#
# Built by hive/agentcore/build_image.sh, whose build context holds only:
#   swarmai-hive.tar.gz  the release package (dist/swarmai-hive-v<version>-linux-arm64.tar.gz)
#   supervisor.py        hive/agentcore/supervisor.py
FROM public.ecr.aws/amazonlinux/amazonlinux:2023

# Step 1 of user_data.py, plus what the image lacks that an EC2 AMI has (sudo and acl:
# Feature Map replay starts its processes as the replay user with sudo, and gives that user
# its sandbox folder with setfacl; hive/replay-host.sh below).
RUN dnf install -y python3.12 python3.12-pip python3.12-devel nodejs22 npm git gcc make \
        tar gzip shadow-utils procps-ng util-linux sudo acl \
    && dnf clean all && rm -rf /var/cache/dnf

RUN useradd -m -s /bin/bash swarm \
    && mkdir -p /home/swarm/.swarm-ai/logs /opt/swarmai \
    && chown -R swarm:swarm /home/swarm/.swarm-ai /opt/swarmai

# Bind-mounted, not COPY'd: the package does not stay in a layer of its own.
RUN --mount=type=bind,source=swarmai-hive.tar.gz,target=/tmp/hive.tar.gz \
    tar xzf /tmp/hive.tar.gz --strip-components=1 -C /opt/swarmai \
    && test -s /opt/swarmai/hive/init.py \
    && bash /opt/swarmai/hive/ensure-node.sh \
    && chown -R swarm:swarm /opt/swarmai

# The host side of Feature Map replay, as an EC2 Hive's first boot and every update run it:
# hive/replay-host.sh taken from the package itself (as the update takes it, never from a tree
# the Hive user owns), run as root (no USER yet) in its image mode: the pinned Chromium's
# system libraries and fonts, bubblewrap, the swarm-replay user, the shared location for the runtime and
# the task tools (outside the Hive user's home, which is 0700 with no way in for that user),
# and the sudoers rule for the Hive user; then the machine's tools (the pinned uv in
# /usr/local/bin, git's fallback identity for SwarmAI's commits), which only warn.
# An EC2 Hive's firewall rule (no metadata service for that user) needs root at run time, which
# a container run as the Hive user does not have. Replay here uses bubblewrap instead: each one
# runs in a private network, process and file view, in which the metadata service does not
# exist, proven by a probe before anything of the repo starts (core/feature_map/replay_ns.py);
# a platform that refused the namespaces would get its walks reported not_run with the reason.
# A failed boundary step fails the build.
RUN --mount=type=bind,source=swarmai-hive.tar.gz,target=/tmp/hive.tar.gz \
    mkdir -p -m 0755 /usr/local/libexec/swarmai \
    && (umask 077; tar xzf /tmp/hive.tar.gz --wildcards --no-wildcards-match-slash -O '*/hive/replay-host.sh' > /usr/local/libexec/swarmai/replay-host.sh) \
    && test -s /usr/local/libexec/swarmai/replay-host.sh \
    && chmod 0700 /usr/local/libexec/swarmai/replay-host.sh \
    && SWARM_USER=swarm bash /usr/local/libexec/swarmai/replay-host.sh image \
    && dnf clean all && rm -rf /var/cache/dnf

COPY --chown=swarm:swarm supervisor.py /opt/swarmai/hive/agentcore/supervisor.py

USER swarm
ENV HOME=/home/swarm
WORKDIR /opt/swarmai/backend

# Step 4 of user_data.py (the dependencies at exactly the versions the package's uv.lock locks,
# hive/install-backend.sh), and its code-intel grammars (a failure only warns, as there).
RUN bash /opt/swarmai/hive/install-backend.sh install /opt/swarmai/backend python3.12 \
    && (.venv/bin/python scripts/bundle_tree_sitter_grammars.py generated/tree_sitter_grammars --deadline 120 \
        || echo "WARN: tree-sitter grammars not bundled; code intel uses its regex path") \
    && rm -rf /home/swarm/.cache/pip

# The pinned Chromium of Feature Map replay must start in this image and render text, with the
# libraries and fonts the replay step above installed: the package's own backend installs the
# pinned runtime (core/feature_map/runtime.py) and launches it, as hive/smoke_package.sh does.
# A library missing from hive/replay-host.sh's list, or no fonts, fails the build here instead
# of on an Elastic Worker. The runtime goes to a throwaway folder (no shared location, its own
# data folder, npm cache and HOME, so nothing the browser or fontconfig writes reaches the Hive
# user's home) removed in this same step, so the image carries none of it: a replay's first run
# on a worker downloads it.
RUN mkdir -p /tmp/launch-check/home \
    && HOME=/tmp/launch-check/home SWARM_REPLAY_SHARED_DIR= SWARM_DATA_DIR=/tmp/launch-check \
        npm_config_cache=/tmp/launch-check/npm timeout 900 .venv/bin/python -m core.feature_map.runtime --launch \
    && rm -rf /tmp/launch-check

# 8080: the AgentCore contract (supervisor). 8081: the Hive backend, reached through the
# session endpoint (the runtime's allowedPorts).
EXPOSE 8080 8081

# PID 1 is the package's reaping init (hive/init.py): a process whose parent exits (the agent
# CLI's shells, git) is reparented to PID 1 and stays a zombie until PID 1 waits for it, which
# the supervisor cannot do without taking the exit codes of its own helpers. It passes a
# SIGTERM on to the supervisor, which stops the backend (supervisor.py main), and exits with
# the supervisor's code.
CMD ["python3.12", "-I", "/opt/swarmai/hive/init.py", "--", "python3.12", "/opt/swarmai/hive/agentcore/supervisor.py"]
