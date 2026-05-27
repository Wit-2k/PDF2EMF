try:
    from .app import main
except ImportError:
    from pdf2emf.app import main


if __name__ == "__main__":
    main()
