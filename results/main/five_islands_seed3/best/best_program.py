# EVOLVE-BLOCK-START
"""Function minimization example for OpenEvolve"""
import numpy as np


def search_algorithm(iterations=1000, bounds=(-5, 5)):
    """
    A simple random search algorithm that often gets stuck in local minima.

    Args:
        iterations: Number of iterations to run
        bounds: Bounds for the search space (min, max)

    Returns:
        Tuple of (best_x, best_y, best_value)
    """
    # Initialize with a random point
    best_x = np.random.uniform(bounds[0], bounds[1])
    best_y = np.random.uniform(bounds[0], bounds[1])
    best_value = evaluate_function(best_x, best_y)

    for _ in range(iterations):
        # Dynamic exploration with decreasing step size
        sigma = 0.1 * (1 - _ / iterations)
        x1 = np.clip(best_x + np.random.normal(0, sigma), bounds[0], bounds[1])
        y1 = np.clip(best_y + np.random.normal(0, sigma), bounds[0], bounds[1])
        value1 = evaluate_function(x1, y1)
        
        x2 = np.random.uniform(bounds[0], bounds[1])
        y2 = np.random.uniform(bounds[0], bounds[1])
        value2 = evaluate_function(x2, y2)
        
        if value1 < best_value:
            best_value = value1
            best_x, best_y = x1, y1
        if value2 < best_value:
            best_value = value2
            best_x, best_y = x2, y2

    return best_x, best_y, best_value


# EVOLVE-BLOCK-END


# This part remains fixed (not evolved)
def evaluate_function(x, y):
    """The complex function we're trying to minimize"""
    return np.sin(x) * np.cos(y) + np.sin(x * y) + (x**2 + y**2) / 20


def run_search():
    x, y, value = search_algorithm()
    return x, y, value


if __name__ == "__main__":
    x, y, value = run_search()
    print(f"Found minimum at ({x}, {y}) with value {value}")
