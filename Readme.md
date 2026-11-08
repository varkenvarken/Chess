
## TODO

- [x] quick return on move so we see our own move immediately on the board, then polling game status every second to see if machine side responded

- [ ] metrics, an enpoint to return those metrics, and the option to display them in a side panel in the frontend. 
      The metrics should include things like number of positions evaluated, max depth reached and time spent in the minimax function

- [ ] options to let the user limit the max depth and evaluation time in the frontend when creating a new game

- [ ] time display

- [ ] stale mate detection, both by having no moves that leave the king safe, or based on repeated same positions
