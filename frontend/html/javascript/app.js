const files = 'abcdefgh';
const ranks = '87654321';
const glyphs = {
    WHITE: { P: '♙', R: '♖', B: '♗', k: '♘', Q: '♕', K: '♔' },
    BLACK: { P: '♟', R: '♜', B: '♝', k: '♞', Q: '♛', K: '♚' },
};

let game = null;
let selectedSquare = null;
let busy = false;
let pollTimer = null;
let renderedMoveHistory = [];
let clockGameId = null;
let clockSide = null;
let clockStartedAt = 0;
let clockElapsed = { WHITE: 0, BLACK: 0 };

const boardElement = document.querySelector('#board');
const errorElement = document.querySelector('#error-message');
const promotionDialog = document.querySelector('#promotion-dialog');
const promotionOptions = document.querySelector('#promotion-options');

document.querySelector('#promotion-cancel').addEventListener('click', () => promotionDialog.close());

async function request(path, options = {}) {
    const response = await fetch(path, {
        headers: { 'Content-Type': 'application/json' },
        ...options,
    });
    const body = await response.json();
    if (!response.ok) throw new Error(body.detail || 'The request could not be completed.');
    return body;
}

function settleActiveClock(now = Date.now()) {
    if (!clockSide) return;
    clockElapsed[clockSide] += Math.max(0, now - clockStartedAt);
    clockStartedAt = now;
}

function formatClock(milliseconds) {
    const totalSeconds = Math.max(0, Math.floor(milliseconds / 1000));
    const hours = Math.floor(totalSeconds / 3600);
    const minutes = Math.floor((totalSeconds % 3600) / 60);
    const seconds = totalSeconds % 60;
    const parts = hours > 0
        ? [hours, minutes, seconds]
        : [minutes, seconds];
    return parts.map((part, index) => index === 0 && hours === 0
        ? String(part).padStart(2, '0')
        : String(part).padStart(2, '0')).join(':');
}

function renderGameClock(now = Date.now()) {
    if (clockSide) {
        const elapsed = clockElapsed[clockSide] + Math.max(0, now - clockStartedAt);
        document.querySelector(`#${clockSide.toLowerCase()}-clock`).textContent = formatClock(elapsed);
    }

    const whiteElapsed = clockElapsed.WHITE + (clockSide === 'WHITE'
        ? Math.max(0, now - clockStartedAt)
        : 0);
    const blackElapsed = clockElapsed.BLACK + (clockSide === 'BLACK'
        ? Math.max(0, now - clockStartedAt)
        : 0);

    document.querySelector('#white-clock').textContent = formatClock(whiteElapsed);
    document.querySelector('#black-clock').textContent = formatClock(blackElapsed);
    document.querySelector('#clock-white').classList.toggle('active', clockSide === 'WHITE');
    document.querySelector('#clock-black').classList.toggle('active', clockSide === 'BLACK');
}

function syncGameClock() {
    if (!game) return;
    const now = Date.now();

    if (clockGameId !== game.id) {
        clockGameId = game.id;
        clockElapsed = { WHITE: 0, BLACK: 0 };
        clockSide = null;
    }

    const nextClockSide = game.terminal_result ? null : game.side_to_move;
    if (nextClockSide !== clockSide) {
        settleActiveClock(now);
        clockSide = nextClockSide;
        clockStartedAt = now;
    }

    renderGameClock(now);
}

setInterval(() => renderGameClock(), 1000);

function lastMachineMoveDestination(gameState) {
    const machineMoveParity = gameState.player_side === 'WHITE' ? 1 : 0;
    for (let index = gameState.move_history.length - 1; index >= 0; index -= 1) {
        const move = gameState.move_history[index];
        if (move.length < 4) continue;
        if (index % 2 === machineMoveParity) return move.slice(2, 4);
    }
    return null;
}

function checkmateMessage(gameState) {
    if (gameState.terminal_result === '1/2-1/2') return 'Draw by stalemate.';
    if (gameState.terminal_result === '1-0') return 'White wins by checkmate.';
    if (gameState.terminal_result === '0-1') return 'Black wins by checkmate.';

    const lastMove = gameState.move_history[gameState.move_history.length - 1];
    if (lastMove?.endsWith('#')) {
        const defeatedSide = gameState.side_to_move === 'WHITE' ? 'White' : 'Black';
        return `${defeatedSide} is checkmated.`;
    }
    const result = lastMove;
    if (result === '1-0') return 'White wins by checkmate.';
    if (result === '0-1') return 'Black wins by checkmate.';
    if (result === '1/2-1/2') return 'Draw by stalemate.';
    return null;
}

function render() {
    if (!game) return;
    syncGameClock();
    boardElement.replaceChildren();
    const resultMessage = checkmateMessage(game);
    const lastMachineSquare = lastMachineMoveDestination(game);
    const displayFiles = game.player_side === 'BLACK' ? [...files].reverse() : files;
    const displayRanks = game.player_side === 'BLACK' ? [...ranks].reverse() : ranks;
    const playerCanMove = !resultMessage && !busy && !game.engine_thinking && game.side_to_move === game.player_side;
    for (let rankIndex = 0; rankIndex < displayRanks.length; rankIndex += 1) {
        for (let fileIndex = 0; fileIndex < displayFiles.length; fileIndex += 1) {
            const squareName = `${displayFiles[fileIndex]}${displayRanks[rankIndex]}`;
            const piece = game.board[squareName];
            const square = document.createElement('button');
            square.type = 'button';
            square.className = `square ${(rankIndex + fileIndex) % 2 === 0 ? 'light' : 'dark'}`;
            square.dataset.square = squareName;
            square.setAttribute('role', 'gridcell');
            square.setAttribute('aria-label', piece ? `${piece.side.toLowerCase()} ${piece.piece} on ${squareName}` : squareName);
            square.draggable = Boolean(piece && piece.side === game.player_side && playerCanMove);
            if (squareName === selectedSquare) square.classList.add('selected');
            if (squareName === lastMachineSquare) square.classList.add('last-machine-move');

            if (piece) {
                const symbol = document.createElement('span');
                symbol.className = `piece ${piece.side.toLowerCase()}`;
                symbol.textContent = glyphs[piece.side][piece.piece];
                square.append(symbol);
            }
            if (fileIndex === 0 || rankIndex === 7) {
                const coordinate = document.createElement('span');
                coordinate.className = 'coordinate';
                coordinate.textContent = fileIndex === 0 && rankIndex === 7 ? `${displayRanks[rankIndex]} ${displayFiles[fileIndex]}` : fileIndex === 0 ? displayRanks[rankIndex] : displayFiles[fileIndex];
                square.append(coordinate);
            }
            square.addEventListener('click', () => handleSquareClick(squareName));
            square.addEventListener('dragstart', (event) => {
                if (!piece || piece.side !== game.player_side || !playerCanMove) {
                    event.preventDefault();
                    return;
                }
                selectedSquare = squareName;
                event.dataTransfer.setData('text/plain', squareName);
                event.dataTransfer.effectAllowed = 'move';
                render();
            });
            square.addEventListener('dragover', (event) => event.preventDefault());
            square.addEventListener('drop', (event) => {
                event.preventDefault();
                const start = event.dataTransfer.getData('text/plain') || selectedSquare;
                if (start) submitMove(start, squareName);
            });
            boardElement.append(square);
        }
    }

    const sideName = game.player_side === 'WHITE' ? 'White' : 'Black';
    const engineSideName = game.player_side === 'WHITE' ? 'Black' : 'White';
    document.querySelector('#turn-marker').textContent = resultMessage || (game.engine_thinking
        ? `${engineSideName} is thinking`
        : `${sideName} to move`);
    const selectedPiece = selectedSquare ? game.board[selectedSquare] : null;
    const hint = resultMessage
        ? 'Game over.'
        : busy
            ? 'Sending move…'
            : game.engine_thinking
                ? `${engineSideName} is thinking…`
                : selectedPiece?.piece === 'K'
                    ? 'Select c1 or g1 to attempt castling when legal'
                    : `${sideName} to move · drag a piece or select two squares`;
    document.querySelector('#board-hint').textContent = hint;
    document.querySelector('#game-slug').textContent = game.slug;
    const playedMoves = game.move_history.filter((move) => move !== '1-0' && move !== '0-1');
    document.querySelector('#status-copy').textContent = resultMessage
        || `${playedMoves.length ? `${playedMoves.length} half-move${playedMoves.length === 1 ? '' : 's'} played.` : 'A new board, ready for the first move.'}`;
    document.querySelector('#game-time-limit').textContent = `${game.time_limit.toLocaleString(undefined, { maximumFractionDigits: 3 })} s`;
    document.querySelector('#game-max-depth').textContent = String(game.max_depth);
    document.querySelector('#move-count').textContent = String(playedMoves.length);
    const metrics = game.last_machine_move_metrics;
    document.querySelector('#metric-time').textContent = metrics ? `${metrics.time_seconds.toFixed(3)} s` : '—';
    document.querySelector('#metric-positions').textContent = metrics ? metrics.positions_evaluated.toLocaleString() : '—';
    document.querySelector('#metric-depth').textContent = metrics ? String(metrics.max_depth) : '—';
    renderHistory();
}

function renderHistory() {
    const history = document.querySelector('#move-list');
    const empty = document.querySelector('#empty-history');
    const moves = game.move_history.filter((move) => move !== '1-0' && move !== '0-1');
    const historyChanged = game.move_history.length !== renderedMoveHistory.length
        || game.move_history.some((move, index) => move !== renderedMoveHistory[index]);
    history.replaceChildren();
    empty.hidden = moves.length > 0;
    for (let index = 0; index < moves.length; index += 2) {
        const item = document.createElement('li');
        const number = document.createElement('span');
        number.className = 'move-number';
        number.textContent = `${Math.floor(index / 2) + 1}.`;
        item.append(number, document.createTextNode(moves[index]));
        if (moves[index + 1]) item.append(document.createTextNode(`  ${moves[index + 1]}`));
        history.append(item);
    }
    if (historyChanged) history.scrollTop = history.scrollHeight;
    renderedMoveHistory = [...game.move_history];
}

function choosePromotionPiece(side) {
    const choices = [
        { piece: 'Q', name: 'Queen', notation: 'q' },
        { piece: 'R', name: 'Rook', notation: 'r' },
        { piece: 'B', name: 'Bishop', notation: 'b' },
        { piece: 'k', name: 'Knight', notation: 'k' },
    ];
    let selectedPromotion = null;
    promotionOptions.replaceChildren();

    return new Promise((resolve) => {
        promotionDialog.addEventListener('close', () => resolve(selectedPromotion), { once: true });
        for (const choice of choices) {
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'promotion-option';
            button.setAttribute('aria-label', `Promote to ${choice.name}`);
            button.addEventListener('click', () => {
                selectedPromotion = choice.notation;
                promotionDialog.close();
            });

            const symbol = document.createElement('span');
            symbol.className = `piece ${side.toLowerCase()}`;
            symbol.textContent = glyphs[side][choice.piece];
            symbol.setAttribute('aria-hidden', 'true');
            button.append(symbol);
            promotionOptions.append(button);
        }
        promotionDialog.showModal();
    });
}

function handleSquareClick(squareName) {
    if (busy || game.engine_thinking || game.side_to_move !== game.player_side) return;
    const piece = game.board[squareName];
    if (selectedSquare) {
        if (selectedSquare === squareName) {
            selectedSquare = null;
            render();
        } else if (piece && piece.side === game.player_side) {
            selectedSquare = squareName;
            render();
        } else {
            submitMove(selectedSquare, squareName);
        }
    } else if (piece && piece.side === game.player_side) {
        selectedSquare = squareName;
        render();
    }
}

async function submitMove(start, end) {
    if (busy || game.engine_thinking || game.side_to_move !== game.player_side || start === end) return;
    const movingPiece = game.board[start];
    const promotionRank = movingPiece?.side === 'WHITE' ? '8' : '1';
    const needsPromotion = movingPiece?.piece === 'P' && end[1] === promotionRank;
    busy = true;
    selectedSquare = null;
    errorElement.hidden = true;
    render();
    let promotion = '';
    if (needsPromotion) {
        promotion = await choosePromotionPiece(movingPiece.side);
        if (!promotion) {
            busy = false;
            render();
            return;
        }
    }
    try {
        game = await request(`/api/games/${game.id}/moves`, {
            method: 'POST',
            body: JSON.stringify({ move: `${start}${end}${promotion}` }),
        });
    } catch (error) {
        errorElement.textContent = error.message;
        errorElement.hidden = false;
    } finally {
        busy = false;
        render();
        if (game?.engine_thinking) pollForEngineMove();
    }
}

function pollForEngineMove() {
    if (!game?.engine_thinking) return;
    const gameId = game.id;
    clearTimeout(pollTimer);
    pollTimer = setTimeout(async () => {
        if (game?.id !== gameId || !game.engine_thinking) return;
        try {
            game = await request(`/api/games/${gameId}`);
            render();
            if (game.engine_thinking) pollForEngineMove();
        } catch (error) {
            errorElement.textContent = error.message;
            errorElement.hidden = false;
        }
    }, 250);
}

async function startNewGame(side) {
    const timeLimitInput = document.querySelector('#time-limit-input');
    const maxDepthInput = document.querySelector('#max-depth-input');
    if (!timeLimitInput.reportValidity() || !maxDepthInput.reportValidity()) return;

    busy = true;
    errorElement.hidden = true;
    const options = { side };
    const timeLimit = timeLimitInput.value;
    const maxDepth = maxDepthInput.value;
    if (timeLimit !== '') options.time_limit = Number(timeLimit);
    if (maxDepth !== '') options.max_depth = Number(maxDepth);
    try {
        game = await request('/api/games', {
            method: 'POST',
            body: JSON.stringify(options),
        });
        selectedSquare = null;
    } catch (error) {
        errorElement.textContent = error.message;
        errorElement.hidden = false;
    } finally {
        busy = false;
        render();
    }
}

document.querySelector('#new-game-white').addEventListener('click', () => startNewGame('WHITE'));
document.querySelector('#new-game-black').addEventListener('click', () => startNewGame('BLACK'));
startNewGame('WHITE');