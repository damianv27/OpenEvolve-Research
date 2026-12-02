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
        # Generate multiple samples for better exploration
        samples = []
        for _ in range(10):
            if np.random.rand() < 0.2:
                x = np.random.uniform(bounds[0], bounds[1])
                y = np.random.uniform(bounds[0], bounds[1])
            else:
                x = best_x + np.random.normal(0, 0.1)
                y = best_y + np.random.normal(0, 0.1)
            x = np.clip(x, bounds[0], bounds[1])
            y = np.clip(y, bounds[0], bounds[1])
            samples.append((x, y))
        
        # Evaluate all samples and select the best
        values = [evaluate_function(x, y) for x, y in samples]
        min_index = np.argmin(values)
        min_value = values[min_index]
        min_x, min_y = samples[min_index]
        
        if min_value < best_value:
            best_value = min_value
            best_x, best_y = min_x, min_y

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
