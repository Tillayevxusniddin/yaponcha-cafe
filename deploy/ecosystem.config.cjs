module.exports = {
  apps: [
    {
      name: "yaponcha-frontend",
      cwd: "/srv/yaponcha",
      script: "/home/deploy/.local/bin/serve",
      interpreter: "/usr/bin/node",
      args: [
        "--single",
        "--listen", "tcp://127.0.0.1:3000",
        "--no-clipboard",
        "--no-port-switching",
        "--no-request-logging",
        "/srv/yaponcha/current/frontend/dist",
      ],
      instances: 1,
      exec_mode: "fork",
      autorestart: true,
      restart_delay: 3000,
      env: { NODE_ENV: "production" },
    },
  ],
};
