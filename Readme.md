# Chess

## Run

```bash
uvicorn --port 8087 server.main:app
```

## TODO

- [x] quick return on move so we see our own move immediately on the board, then polling game status every second to see if machine side responded

- [x] record search time, positions evaluated, and maximum depth for the last machine move; expose and display those metrics in game state

- [ ] options to let the user limit the max depth and evaluation time in the frontend when creating a new game

- [ ] time display

- [ ] stale mate detection, both by having no moves that leave the king safe, or based on repeated same positions
