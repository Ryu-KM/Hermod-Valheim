"""
This file contains the main logic for the Hermond application, 
which is responsible for monitoring, managing system resources, and starting/stopping the application. 
"""
import os
import sys
import logging
import dotenv

# Set up logging configuration
logging.basicConfig(level=logging.INFO)

# Load environment variables from .env file
dotenv.load_dotenv()


def start_application():
    """
    Starts the Hermond application.
    """
    logging.info("Starting Hermond application...")
    # Add logic to initialize and start the application
    # For example, you might want to check system resources, load configurations, etc.
    logging.info("Hermond application started successfully.")



def stop_application():
    """
    Stops the Hermond application.
    """
    logging.info("Stopping Hermond application...")
    # Add logic to gracefully stop the application
    # For example, you might want to release resources, save state, etc.
    logging.info("Hermond application stopped successfully.")


def main():
    """
    Main entry point for the Hermond application.
    """
    if len(sys.argv) < 2:
        logging.error("No command provided. Use 'start' or 'stop'.")
        sys.exit(1)

    command = sys.argv[1].lower()

    if command == "start":
        start_application()
    elif command == "stop":
        stop_application()
    else:
        logging.error(f"Unknown command: {command}. Use 'start' or 'stop'.")
        sys.exit(1)

if __name__ == "__main__":
    main()